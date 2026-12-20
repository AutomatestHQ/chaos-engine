"""Wave stagger."""
import threading
DEFAULT_PREFIX_STAGGER_MS=5000
def dispatch_staggered_wave(ws,*,stagger_ms=5000):
 if len(ws)<=1 or stagger_ms<=0:return {"results":[w(lambda:None) for w in ws],"telemetry":[{"worker_index":i,"trigger":"single_worker" if len(ws)==1 else "disabled"} for i in range(len(ws))]}
 res,ev=[None]*len(ws),threading.Event()
 def go(i,f):
  try:res[i]=f(ev.set if not i else (lambda:None))
  except Exception as e:res[i]=e
  finally:
   if not i:ev.set()
 t0=threading.Thread(target=go,args=(0,ws[0]));t0.start();tr="stream_start" if ev.wait(stagger_ms/1000) else "timeout_elapsed"
 ts=[t0]+[threading.Thread(target=go,args=(i,ws[i])) for i in range(1,len(ws))];[t.start() for t in ts[1:]];[t.join() for t in ts]
 return {"results":res,"telemetry":[{"worker_index":0,"trigger":"leader"}]+[{"worker_index":i,"trigger":tr} for i in range(1,len(ws))]}
