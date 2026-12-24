// The demo screen's stand-in for the local screen's server (docs/IMPLEMENTATION_PLAN.md
// §4.5, D-78), loaded before app.js. demo/build.py wrote the server's answers for the
// example experiments into data/; this answers the screen's GET requests from those files
// and refuses everything else: no design conversation, analysis or computing again here.
"use strict";

(() => {
  const load = window.fetch.bind(window);
  const REFUSAL = "This does not work in the demo. Install the tool on your computer to use it.";
  const FILES = [
    [/^\/api\/strings$/, () => "data/strings.json"],
    [/^\/api\/experiments$/, () => "data/experiments.json"],
    [/^\/api\/experiments\/([\w.-]+)$/, (id) => `data/experiments/${id}.json`],
    [/^\/api\/experiments\/([\w.-]+)\/dashboard$/, (id) => `data/dashboards/${id}.json`],
  ];
  const answer = (body, status) =>
    new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

  window.fetch = async (input, options = {}) => {
    const path = String(input).split("?")[0];
    if ((options.method ?? "GET") === "GET") {
      if (path === "/api/conversations") return answer([], 200); // none is ever running
      for (const [pattern, file] of FILES) {
        const match = path.match(pattern);
        if (match) return load(file(...match.slice(1)));
      }
    }
    return answer({ error: t(REFUSAL) }, 403); // t: app.js, once the strings are in
  };
})();
