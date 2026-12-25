importScripts("runtime/pyodide.js");
const engine = (async () => {
  const [py, archive] = await Promise.all([
    loadPyodide({indexURL: new URL("runtime/", self.location.href).href}),
    fetch("engine.zip").then(response => {
      if (!response.ok) throw Error("Pricing engine download failed");
      return response.arrayBuffer();
    })
  ]);
  py.unpackArchive(archive, "zip");
  py.runPython("from browser_engine import call, call_measure");
  return {call: py.globals.get("call"), measure: py.globals.get("call_measure")};
})();

// STEP holds exact surfaces, and this library only gives triangles: one mesh for each solid and for each surface outside one.
// Loaded when the first STEP file arrives.
let cad;
async function readStep(bytes) {
  if (!cad) {
    importScripts("step/occt-import-js.js");
    cad = occtimportjs({locateFile: name => "step/" + name});
    cad.catch(() => { cad = undefined; });        // an interrupted download: the next file tries again
  }
  const found = (await cad).ReadStepFile(bytes, {linearUnit: "millimeter", linearDeflectionType: "absolute_value",
    linearDeflection: 0.01, angularDeflection: 0.1});
  if (!found.success || !found.meshes.length) throw Error("not a readable STEP file");
  return found.meshes;
}

function toStl(meshes, count) {
  const stl = new DataView(new ArrayBuffer(84 + 50 * count));
  stl.setUint32(80, count, true);
  let at = 84;
  for (const {index, attributes} of meshes) {
    const points = attributes.position.array;
    for (let i = 0; i < index.array.length; i += 3) {
      at += 12;                           // the normal: nobody reads it
      for (let corner = 0; corner < 3; corner++)
        for (let axis = 0; axis < 3; axis++, at += 4) stl.setFloat32(at, points[index.array[i + corner] * 3 + axis], true);
      at += 2;
    }
  }
  return new Uint8Array(stl.buffer);
}

// The last line of a Python traceback without the name of the exception
const reason = err => String(err.message || err).trim().split("\n").pop().replace(/^\w*Error: /, "");

async function measure({measure}, file) {
  const bytes = new Uint8Array(await file.arrayBuffer());
  if (!/\.(step|stp)$/i.test(file.name)) return JSON.parse(measure(file.name, bytes));
  const meshes = await readStep(bytes).catch(err => { throw Error(file.name + ": " + reason(err)); });
  const triangles = meshes.map(mesh => mesh.index.array.length / 3);
  return JSON.parse(measure(file.name, toStl(meshes, triangles.reduce((a, b) => a + b)), triangles));
}

self.onmessage = async ({data: {id, method, data}}) => {
  try {
    const py = await engine;
    const result = method === "measure" ? await measure(py, data.file) : JSON.parse(py.call(method, JSON.stringify(data)));
    self.postMessage({id, result});
  } catch (err) {
    self.postMessage({id, error: reason(err)});
  }
};
