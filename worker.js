/* Run the existing Python engine inside this browser, not on a server. */
const PYODIDE_URL = 'https://cdn.jsdelivr.net/pyodide/v0.27.7/full/';
const FILES = [
  'engine/__init__.py', 'engine/game.py', 'engine/actions.py',
  'engine/player.py', 'engine/scoring.py', 'bots/__init__.py',
  'bots/policies.py', 'bots/strategic.py', 'bots/strategic_v1.py', 'data/cards.json',
  'data/wonders.json', 'experiments/run_102k_strategy/trained_weights.json', 'experiments/run_v2_formal/trained_weights.json',
  'bots/strategic_v3.py', 'bots/strategic_v3_opening.py',
  'experiments/run_v3_opening_refined/trained_opening.json', 'browser_session.py'
];

async function initialize() {
  importScripts(PYODIDE_URL + 'pyodide.js');
  const pyodide = await loadPyodide({indexURL: PYODIDE_URL});
  const content = await Promise.all(FILES.map(async (path) => {
    const asset = new URL(path, self.location.href);
    asset.search = self.location.search;
    const response = await fetch(asset, {cache: 'no-cache'});
    if (!response.ok) throw new Error(`Unable to load ${path} (${response.status})`);
    return [path, await response.text()];
  }));
  for (const [path, text] of content) {
    const filename = '/home/pyodide/' + path;
    pyodide.FS.mkdirTree(filename.substring(0, filename.lastIndexOf('/')));
    pyodide.FS.writeFile(filename, text, {encoding: 'utf8'});
  }
  await pyodide.runPythonAsync("import sys; sys.path.insert(0, '/home/pyodide'); from browser_session import dispatch_json");
  return pyodide;
}

const ready = initialize();
let queue = Promise.resolve();
self.onmessage = (event) => {
  const request = event.data;
  queue = queue.then(async () => {
    try {
      const pyodide = await ready;
      pyodide.globals.set('_browser_request', JSON.stringify(request));
      const json = await pyodide.runPythonAsync('dispatch_json(_browser_request)');
      self.postMessage({id: request.id, state: JSON.parse(json)});
    } catch (error) {
      self.postMessage({id: request.id, error: String(error)});
    }
  });
};
