# 7 Wonders practice game: static deployment

This directory is a self-contained snapshot of the existing game, its three
trained heuristic bots, card/wonder data and browser UI. The Python engine runs
in the browser via Pyodide, so no Python server is needed after deployment.

Select AI V3 and start a new game to play against the fitted opening policy with third-age search.

## GitHub Pages

Upload the **contents of this directory** to the root of a GitHub repository,
or select the directory using a compatible static hosting build. In the
repository settings, enable Pages for the branch/root you uploaded. The page
entry point is `index.html`. No build step or environment variables are needed.

The browser downloads Pyodide 0.27.7 from jsDelivr on startup. Internet access
is required and the first load may take time. A modern browser with WebAssembly
and Web Worker support is required. All games and decisions execute locally in
the browser. Game state is held in memory and is lost on refresh or closing the
tab. Two browser tabs have separate games.

## Local preview

From this directory, run `python -m http.server 8000`, then open
`http://localhost:8000/`. Directly opening `index.html` as a `file://` URL does
not work because browsers restrict workers and file fetching.

## Verification and known limitations

The game uses the original reference engine, data and trained heuristic bot
weights. Rules and bot strength remain under development. This distribution does
not contain the training pipeline or historical experiment data. No external
game site is contacted and this project is not affiliated with the publisher.
The card and wonder data should only be published where you have permission to
do so.
