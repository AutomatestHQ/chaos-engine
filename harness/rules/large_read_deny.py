"""PreToolUse guard for unranged large Reads (dump>=8192, any>=262144, images<10 MiB)."""
from __future__ import annotations
import math,os,stat
DUMP_BYTES,ANY_BYTES,IMAGE_BYTES=8192,262144,10*1024*1024
DUMP_SUFFIXES=frozenset({".html",".xml",".log",".har"})
IMAGE_SUFFIXES=frozenset({".png",".jpg",".jpeg",".webp"})
VIDEO_SUFFIXES=frozenset({".mp4",".webm",".mov",".mkv"})
AUDIO_SUFFIXES=frozenset({".mp3",".wav",".m4a",".aac",".ogg",".opus",".flac"})
DOC_SUFFIXES=frozenset({".pdf",".docx",".doc",".pptx",".ppt",".odt",".odp"})
_JPEG_MARKERS=frozenset({0xDB,0xDD,0xFE,*range(0xC0,0xC5),*range(0xE0,0xF0)})
READ_NAMES=frozenset({"read","view","readfile","readmanyfiles"})
PATH_KEYS=("file_path","filePath","path","Path","AbsolutePath","target_file","TargetFile")
RANGE_KEYS=frozenset({"offset","limit","start_line","end_line","startLine","endLine","StartLine","EndLine","line_offset","line_limit","head_limit","view_range","range"})
def _read_tool(n):return "".join(c for c in str(n or "").casefold() if c.isalpha()) in READ_NAMES
def _present(v):
    if v is None or v is False:return False
    if isinstance(v,str):return bool(v.strip())
    return bool(v) if isinstance(v,(list,tuple,dict)) else True
def _nonneg_num(v):return type(v) in (int,float) and math.isfinite(v) and v>=0
def _pos_int(v):return type(v) is int and v>=1
def _first_val(d,keys):
    for k in keys:
        if k in d and d[k] is not None:return d[k]
    return None
def _media_ranged(ti,sfx):
    if sfx in VIDEO_SUFFIXES or sfx in AUDIO_SUFFIXES:
        okeys=("VideoOptions","video_options") if sfx in VIDEO_SUFFIXES else ("AudioOptions","audio_options")
        opts=_first_val(ti,okeys)
        if not isinstance(opts,dict):return False
        st,et=_first_val(opts,("StartTime","start_time","startTime")),_first_val(opts,("EndTime","end_time","endTime"))
        if st is None and et is None:return False
        if (st is not None and not _nonneg_num(st)) or (et is not None and not _nonneg_num(et)):return False
        if st is not None and et is not None and et<=st:return False
        if sfx in VIDEO_SUFFIXES:
            fps=_first_val(opts,("FPS","fps"))
            if fps is not None and not (type(fps) in (int,float) and math.isfinite(fps) and 0<fps<=24):return False
        return True
    if sfx in DOC_SUFFIXES:
        opts=_first_val(ti,("DocumentOptions","document_options"))
        if not isinstance(opts,dict):return False
        sp,ep=_first_val(opts,("StartPage","start_page","startPage")),_first_val(opts,("EndPage","end_page","endPage"))
        if sp is None and ep is None:return False
        if (sp is not None and not _pos_int(sp)) or (ep is not None and not _pos_int(ep)):return False
        if sp is not None and ep is not None and ep<sp:return False
        return True
    return False
def _ranged(ti,sfx=""):
    if any(_present(ti.get(k)) for k in RANGE_KEYS if k in ti):return True
    return bool(sfx and _media_ranged(ti,sfx))
def _absolute(p):return p.startswith(("/","\\")) or (len(p)>2 and p[1]==":")
def _join(cwd,p):return p if _absolute(p) or not cwd else cwd.rstrip("/\\")+"/"+p
def _file(ti,cwd):
    for k in PATH_KEYS:
        v=ti.get(k)
        if isinstance(v,str) and v.strip():return _join(cwd,v.strip())
    return None
def _base(p):return p.replace("\\","/").rsplit("/",1)[-1]
def _suffix(p):
    nm=_base(p);d=nm.rfind(".")
    return "" if d<=0 else nm[d:].casefold()
def _is_binary_image(path: str, handle=None, *, file_size: int | None = None) -> bool:
    sfx=_suffix(path)
    if sfx not in IMAGE_SUFFIXES:return False
    try:
        if handle is None:
            if not stat.S_ISREG(os.stat(path).st_mode):return False
            with open(path,"rb") as own:
                fst=os.fstat(own.fileno())
                if not stat.S_ISREG(fst.st_mode):return False
                return _is_binary_image(path,own,file_size=fst.st_size if file_size is None else file_size)
        if file_size is None:
            fst=os.fstat(handle.fileno())
            if not stat.S_ISREG(fst.st_mode):return False
            file_size=fst.st_size
        handle.seek(0);h=handle.read(16)
    except OSError:return False
    if sfx==".png":return h[:16]==b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR"
    if sfx in (".jpg",".jpeg"):return len(h)>=4 and h[:3]==b"\xff\xd8\xff" and h[3] in _JPEG_MARKERS
    return len(h)>=16 and h[:4]==b"RIFF" and h[8:12]==b"WEBP" and h[12:16] in (b"VP8 ",b"VP8L",b"VP8X") and (rs:=int.from_bytes(h[4:8],"little"))>=12 and (file_size is None or rs+8==file_size)
def deny_reason(tool_name: object, tool_input: object, cwd: str | None = None) -> str | None:
    """Return a deny string, or None when this Read may run."""
    if not _read_tool(tool_name) or not isinstance(tool_input,dict):return None
    path=_file(tool_input,cwd)
    if path is None:return None
    sfx=_suffix(path)
    if _ranged(tool_input,sfx):return None
    try:st=os.stat(path)
    except OSError:return None
    if not stat.S_ISREG(st.st_mode):return None
    sz=st.st_size
    if not (sfx in DUMP_SUFFIXES and sz>=DUMP_BYTES) and sz<ANY_BYTES:return None
    is_img=False
    if sz>=ANY_BYTES and sfx in IMAGE_SUFFIXES:
        try:fd=os.open(path,os.O_RDONLY|getattr(os,"O_NONBLOCK",0)|getattr(os,"O_BINARY",0))
        except FileNotFoundError:return None
        except OSError:pass
        else:
            try:
                fst=os.fstat(fd)
                if not stat.S_ISREG(fst.st_mode):return None
                sz=fst.st_size
                if sz<ANY_BYTES:return None
                with os.fdopen(fd,"rb") as f:fd=-1;is_img=_is_binary_image(path,f,file_size=sz)
            except OSError:is_img=False
            finally:
                if fd>=0:os.close(fd)
    nm=_base(path) or path
    if is_img:return None if sz<IMAGE_BYTES else f"Read denied: {nm} is {sz} bytes (image cap {IMAGE_BYTES} bytes). Resize or compress the image, or inspect it with a script."
    return f"Read denied: {nm} is {sz} bytes. Use a ranged Read, rg or tail, or a script that prints only the answer."
