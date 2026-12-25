// The pricing engine: the Python package, running in a worker of this page. It sends nothing anywhere.
const worker = new Worker("engine-worker.js");
const requests = new Map();
let serial = 0;
function invoke(method,data) {
  return new Promise((resolve,reject)=>{
    const id=++serial;
    requests.set(id,{resolve,reject});
    worker.postMessage({id,method,data});
  });
}
worker.onmessage = ({data:{id,result,error}})=>{
  const task=requests.get(id);
  requests.delete(id);
  if(error)task.reject(Error(error));
  else task.resolve(result);
};
worker.onerror = event=>{
  for(const task of requests.values())task.reject(Error(event.message||"Cannot load pricing engine. Reload this page."));
  requests.clear();
};
