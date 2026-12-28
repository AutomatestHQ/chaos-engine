import tempfile, unittest
from pathlib import Path
from runtime.cob_crush import confine, confine_claimed, file_access_guard, headless_env, nested_commands, record_read, ring_cap, stale_write
from runtime.edit_session_ledger import begin, commit, stale_guard
from runtime.exempt_commands import is_exempt_tool_call
class T(unittest.TestCase):
 def test_realpath_and_stale_and_headless(self):
  with tempfile.TemporaryDirectory() as td:
   root = Path(td)
   inside = root / "a.txt"
   inside.write_text("one", encoding="utf-8")
   self.assertEqual(inside.resolve(), confine(root, inside))
   with self.assertRaises(ValueError):
    confine(root, root.parent / "outside.txt")
   escaped = root / ".." / root.name / ".." / "outside.txt"
   with self.assertRaises(ValueError):
    confine_claimed(root, escaped)
   state = root / "reads.json"
   record_read(state, "s", inside)
   inside.write_text("two", encoding="utf-8")
   self.assertIn("CE_STALE_FILE_WRITE", stale_write(state, "s", inside))
   env = headless_env({})
   self.assertEqual("0", env["GIT_TERMINAL_PROMPT"])
   self.assertIn(b"omitted", ring_cap(b"x" * 100000))
 def test_edit_session_records_and_blocks_stale_write(self):
  with tempfile.TemporaryDirectory() as td:
   path = Path(td) / "edit.otio"
   path.write_text('{"tracks":[]}', encoding="utf-8")
   state = Path(td) / "state"
   session = begin(path, state)
   path.write_text('{"tracks":[{"id":"changed"}]}', encoding="utf-8")
   self.assertIn("CE_STALE_FILE_WRITE", stale_guard(state / "reads.json", "edit", path))
   plan = commit(path, session, {"tracks": []}, state)
   self.assertFalse(plan["committed"])
 def test_live_auto_allow_and_pretool_file_guard(self):
  nested = nested_commands("echo $(rm -rf /tmp/x)")
  self.assertIn("rm -rf /tmp/x", nested)
  self.assertFalse(is_exempt_tool_call("bash", {"command": "echo $(rm -rf /tmp/x)"}))
  with tempfile.TemporaryDirectory() as td:
   root = Path(td)
   (root / ".git").mkdir()
   target = root / "note.txt"
   target.write_text("one", encoding="utf-8")
   self.assertEqual("", file_access_guard("Read", {"path": str(target)}, root, "s"))
   target.write_text("two", encoding="utf-8")
   self.assertIn("CE_STALE_FILE_WRITE", file_access_guard("Write", {"path": str(target)}, root, "s"))
   outside = root.parent / "escape.txt"
   self.assertIn("escape", file_access_guard("Write", {"path": str(root / ".." / "escape.txt")}, root, "s"))
   self.assertTrue(str(outside))
 def test_corrupt_and_concurrent_read_state(self):
  import concurrent.futures as cf, json
  with tempfile.TemporaryDirectory() as td:
   r=Path(td);(r/".git").mkdir();st=r/".chaos-engine-state";st.mkdir();s=st/"read-files.json"
   s.write_text('[{"session_id":"s","realpath":"/x"}]BAD',encoding="utf-8")
   fs=[r/f"c{i}.txt" for i in range(8)]
   for i,f in enumerate(fs):f.write_text(f"{i}",encoding="utf-8")
   self.assertEqual("",stale_write(s,"s",fs[0]))
   self.assertEqual("",file_access_guard("Read",{"path":str(fs[0])},r,"s"))
   self.assertEqual(1,len(json.loads(s.read_text("utf-8"))))
   with cf.ThreadPoolExecutor(8) as ex:list(ex.map(lambda p:record_read(s,"c",p),fs))
   self.assertEqual(8,len([x for x in json.loads(s.read_text("utf-8")) if x["session_id"]=="c"]))
   self.assertEqual("",file_access_guard("EditFile",{"path":str(fs[0])},r,"c"))
 def test_unread_file_overwrite_guard_1378(self):
  with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as out_td:
   root = Path(td); (root / ".git").mkdir()
   fresh = root / "new.txt"
   empty = root / "empty.txt"; empty.write_bytes(b"")
   existing = root / "data.txt"; existing.write_text("keep", encoding="utf-8")
   outside = Path(out_td) / "scratch.txt"; outside.write_text("ext", encoding="utf-8")
   self.assertEqual("", file_access_guard("Write", {"file_path": str(fresh)}, root, "s"))
   self.assertEqual("", file_access_guard("Write", {"file_path": str(empty)}, root, "s"))
   self.assertIn("CE_UNREAD_FILE_OVERWRITE", file_access_guard("Write", {"file_path": str(existing)}, root, "s"))
   self.assertIn("CE_UNREAD_FILE_OVERWRITE", file_access_guard("write_file", {"Path": str(existing), "Overwrite": True}, root, "s"))
   self.assertEqual("", file_access_guard("write_file", {"Path": str(existing), "Append": True}, root, "s"))
   self.assertEqual("", file_access_guard("Edit", {"file_path": str(existing)}, root, "s"))
   self.assertEqual("", file_access_guard("edit_file", {"Path": str(existing)}, root, "s"))
   self.assertEqual("", file_access_guard("Write", {"file_path": str(outside)}, root, "s"))
   self.assertEqual("", file_access_guard("Read", {"path": str(existing)}, root, "s"))
   self.assertEqual("", file_access_guard("write_file", {"Path": str(existing), "Overwrite": True}, root, "s"))
   existing.write_text("changed", encoding="utf-8")
   self.assertIn("CE_STALE_FILE_WRITE", file_access_guard("Write", {"file_path": str(existing)}, root, "s"))
 def test_r1_p2_6_append_grep_large_and_ro_state(self):
  import json, os
  with tempfile.TemporaryDirectory() as td:
   root = Path(td); (root / ".git").mkdir()
   existing = root / "data.txt"; existing.write_text("keep", encoding="utf-8")
   self.assertIn("CE_UNREAD_FILE_OVERWRITE", file_access_guard("write_file", {"Path": str(existing), "Append": "false"}, root, "s"))
   self.assertIn("CE_UNREAD_FILE_OVERWRITE", file_access_guard("write_file", {"Path": str(existing), "append": "0"}, root, "s"))
   self.assertEqual("", file_access_guard("grep", {"path": str(existing)}, root, "s"))
   self.assertEqual("", file_access_guard("GrepSearch", {"path": str(existing)}, root, "s"))
   self.assertIn("CE_UNREAD_FILE_OVERWRITE", file_access_guard("Write", {"file_path": str(existing)}, root, "s"))
   big = root / "big.bin"
   with open(big, "wb") as fh:
    fh.truncate(8 * 1024 * 1024 + 1)
   self.assertEqual("", file_access_guard("Read", {"path": str(big)}, root, "s"))
   rows = json.loads((root / ".chaos-engine-state" / "read-files.json").read_text("utf-8"))
   big_row = next(r for r in rows if r["realpath"] == str(big.resolve()))
   self.assertIsNone(big_row["sha256"])
   self.assertEqual(8 * 1024 * 1024 + 1, big_row["size"])
   self.assertEqual("", file_access_guard("Write", {"file_path": str(big)}, root, "s"))
   st = big.stat()
   os.utime(big, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
   self.assertIn("CE_STALE_FILE_WRITE", file_access_guard("Write", {"file_path": str(big)}, root, "s"))
  with tempfile.TemporaryDirectory() as td:
   root = Path(td); (root / ".git").mkdir()
   (root / ".chaos-engine-state").write_text("blocker", encoding="utf-8")
   f = root / "a.txt"; f.write_text("x", encoding="utf-8")
   self.assertEqual("", file_access_guard("Read", {"path": str(f)}, root, "s"))
  with tempfile.TemporaryDirectory() as td:
   root = Path(td); (root / ".git").mkdir()
   f = root / "denied.txt"; f.write_text("keep", encoding="utf-8")
   self.assertEqual("", file_access_guard("Read", {"path": str(f)}, root, "s", record_reads=False))
   self.assertIn("CE_UNREAD_FILE_OVERWRITE", file_access_guard("Write", {"file_path": str(f)}, root, "s"))
 def test_read_files_ttl_prune_and_row_cap(self):
  import json,time;from runtime import cob_crush as cc
  with tempfile.TemporaryDirectory() as td:
   r=Path(td);s,f=r/"rf.json",r/"a.txt";f.write_text("x","utf-8");now=int(time.time()*1000)
   s.write_text(json.dumps([{"session_id":"old","realpath":"/o","read_at_ms":now-cc._READ_ROW_TTL_MS-1},{"session_id":"bad","realpath":"/b"},{"session_id":"inf","realpath":"/i","read_at_ms":float("inf")},{"session_id":"huge","realpath":"/h","read_at_ms":10**400},{"session_id":"fut","realpath":"/ft","read_at_ms":now+999999}]+[{"session_id":f"s{i}","realpath":f"/f{i}","read_at_ms":now-i} for i in range(cc._MAX_READ_ROWS+5)]),"utf-8")
   cc.record_read(s,"cur",f);rows=json.loads(s.read_text("utf-8"));sids={x["session_id"] for x in rows}
   self.assertEqual(cc._MAX_READ_ROWS,len(rows));self.assertNotIn("old",sids);self.assertNotIn("bad",sids);self.assertNotIn("inf",sids);self.assertNotIn("huge",sids);self.assertNotIn("fut",sids);self.assertIn("cur",sids);self.assertIn("s0",sids);self.assertNotIn(f"s{cc._MAX_READ_ROWS+4}",sids)
 def test_1387_per_session_read_files_quota(self):
  import json,time;from runtime import cob_crush as cc
  with tempfile.TemporaryDirectory() as td:
   r=Path(td);s,f=r/"rf.json",r/"b.txt";f.write_text("y","utf-8");now=int(time.time()*1000)
   seed=([{"session_id":"light","realpath":f"/l{i}","read_at_ms":now-5000+i} for i in range(10)]
         +[{"session_id":"heavy","realpath":f"/h{i}","read_at_ms":now-600+i} for i in range(600)])
   s.write_text(json.dumps(seed),"utf-8")
   cc.record_read(s,"heavy",f);rows=json.loads(s.read_text("utf-8"))
   self.assertEqual(cc._MAX_READ_ROWS,len(rows))
   self.assertEqual(10,sum(1 for x in rows if x["session_id"]=="light"))
   self.assertEqual(cc._MAX_READ_ROWS-10,sum(1 for x in rows if x["session_id"]=="heavy"))
   even=([{"session_id":"a","realpath":f"/a{i}","read_at_ms":now-1000+i} for i in range(300)]
         +[{"session_id":"b","realpath":f"/b{i}","read_at_ms":now-500+i} for i in range(300)])
   capped=cc._cap_read_rows(even,cc._MAX_READ_ROWS)
   self.assertEqual(cc._MAX_READ_ROWS//2,sum(1 for x in capped if x["session_id"]=="a"))
   self.assertEqual(cc._MAX_READ_ROWS//2,sum(1 for x in capped if x["session_id"]=="b"))
   self.assertEqual([],cc._cap_read_rows(even,0))
   self.assertEqual([],cc._cap_read_rows(even,-1))
   self.assertEqual(1,len(cc._cap_read_rows([{"session_id":"x","realpath":"/p","read_at_ms":10},{"session_id":"x","realpath":"/p","read_at_ms":20},{"session_id":"bad"}],5)))
   self.assertEqual(1,len(cc._cap_read_rows([{"session_id":"x","realpath":"/p","read_at_ms":10**400}],5)))
if __name__ == "__main__":
 unittest.main()
