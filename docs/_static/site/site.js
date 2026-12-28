/* The official pages: menu, theme, video, mesh under a result, and the amber line.
   Without this file every page still reads and works; only these comforts are missing. */
(function () {
  "use strict";
  const root = document.documentElement;
  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  const $ = (selector, within) => (within || document).querySelector(selector);
  const $$ = (selector, within) => Array.from((within || document).querySelectorAll(selector));

  // Menu of small screens
  const menu = $(".menu");
  menu.addEventListener("click", () => {
    const open = menu.getAttribute("aria-expanded") !== "true";
    menu.setAttribute("aria-expanded", String(open));
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && menu.getAttribute("aria-expanded") === "true") {
      menu.setAttribute("aria-expanded", "false");
      menu.focus();
    }
  });

  // Theme, with the key the documentation uses
  const theme = $(".theme");
  const system = matchMedia("(prefers-color-scheme: dark)");
  const isDark = () =>
    root.dataset.theme === "dark" || (root.dataset.theme !== "light" && system.matches);
  const label = () => theme.setAttribute("aria-label", isDark() ? theme.dataset.light : theme.dataset.dark);
  theme.addEventListener("click", () => {
    root.dataset.theme = isDark() ? "light" : "dark";
    try { localStorage.setItem("theme", root.dataset.theme); } catch (e) { /* private window */ }
    label();
  });
  label();

  // Video: its files are asked for only after the page is ready, and never with reduced motion
  const video = $(".wake video");
  const pause = $(".pause");
  if (video) {
    const say = () => { pause.textContent = video.paused ? pause.dataset.play : pause.dataset.pause; };
    const start = () => {
      $$("source[data-src]", video).forEach((source) => {
        source.src = source.dataset.src;
        source.removeAttribute("data-src");
      });
      if (video.readyState === 0) video.load();
      video.play().catch(say);
    };
    video.addEventListener("play", say);
    video.addEventListener("pause", say);
    pause.addEventListener("click", () => (video.paused ? start() : video.pause()));
    say();
    const saving = navigator.connection && navigator.connection.saveData;
    if (!calm.matches && !saving) {
      if (document.readyState === "complete") start();
      else addEventListener("load", start);
    }
  }

  // Mesh under a result: the pointer shows it by CSS; a click or the keyboard holds it
  $$(".reveal").forEach((button) => {
    button.addEventListener("click", () => {
      button.setAttribute("aria-pressed", String(button.getAttribute("aria-pressed") !== "true"));
    });
  });

  const svg = (name, attributes) => {
    const node = document.createElementNS("http://www.w3.org/2000/svg", name);
    Object.entries(attributes).forEach(([key, value]) => node.setAttribute(key, value));
    return node;
  };

  // Lines from the marked lines of the model to the parts of the picture they set
  const pair = $(".pair-grid");
  let links;
  const drawLinks = () => {
    if (!pair) return;
    if (links) links.remove();
    links = null;
    if (innerWidth < 1080) return;
    const box = pair.getBoundingClientRect();
    links = svg("svg", { class: "links", width: box.width, height: box.height, "aria-hidden": "true" });
    $$("mark[data-link]", pair).forEach((mark) => {
      const pin = $(`[data-pin="${mark.dataset.link}"]`, pair);
      const from = mark.getBoundingClientRect();
      const to = pin.getBoundingClientRect();
      const x0 = from.right - box.left;
      const y0 = from.top + from.height / 2 - box.top;
      const x1 = to.left - box.left;
      const y1 = to.top + to.height / 2 - box.top;
      const bend = Math.max(40, (x1 - x0) / 2);
      links.append(svg("path", { d: `M${x0} ${y0}C${x0 + bend} ${y0} ${x1 - bend} ${y1} ${x1} ${y1}` }));
    });
    pair.append(links);
  };

  // The amber line: from the wave of the O, down the margins, through the measured curve
  let line;
  const drawLine = () => {
    if (line) line.remove();
    line = null;
    const o = $(".big-o .mark-wave");
    const curve = $(".plot-curve");
    if (!o || !curve) return;
    const main = $("main");
    const origin = main.getBoundingClientRect();
    const at = (node, end) => {
      const matrix = node.getScreenCTM();
      const p = node.getPointAtLength(end ? node.getTotalLength() : 0).matrixTransform(matrix);
      return [p.x - origin.left, p.y - origin.top];
    };
    const width = origin.width;
    const gutter = Math.max(9, parseFloat(getComputedStyle(main).getPropertyValue("--gutter-line")) || 24);
    const left = gutter;
    const right = width - gutter;
    const edge = (selector) => {
      const box = $(selector).getBoundingClientRect();
      return [box.top - origin.top, box.bottom - origin.top];
    };
    const [x0, y0] = at(o, false);
    const [cx, cy] = at(curve, false);
    const [ex, ey] = at(curve, true);
    const pad = parseFloat(getComputedStyle($(".physics")).paddingTop);
    const bow = pad * 0.42;
    const between = (selector) => edge(selector)[0] + pad * 0.42;  // middle of the space above
    const cross = between(".physics");
    const back = between(".proof");
    const turn = between(".plates");
    const plates = edge(".plates");
    const k = Math.min(140, width * 0.12);
    const first = [
      `M${x0} ${y0}`,
      `C${x0 - (x0 - left) * 0.6} ${y0 + (x0 - left) * 0.9} ${left} ${y0 + 40} ${left} ${y0 + 40 + k}`,
      `L${left} ${cross - bow}`,
      `C${left} ${cross + bow} ${right} ${cross - bow} ${right} ${cross + bow}`,
      `L${right} ${back - bow}`,
      `C${right} ${back + bow} ${left} ${back - bow} ${left} ${back + bow}`,
      `L${left} ${cy - (cx - left)}`,
      `Q${left} ${cy} ${cx} ${cy}`,
    ].join("");
    const lane = (ex + right) / 2;
    const second = width >= 1080
      ? `M${ex} ${ey}C${ex + 34} ${ey - 60} ${ex + 34} ${ey} ${ex + 34} ${ey + 60}L${ex + 34} ${turn - bow}` +
        `C${ex + 34} ${turn + bow * 0.6} ${lane} ${turn} ${lane + 40} ${turn}S${right} ${turn} ${right} ${turn + bow * 2}L${right} ${plates[1]}`
      : `M${ex} ${ey}Q${right} ${ey} ${right} ${ey + (right - ex)}L${right} ${plates[1]}`;
    line = svg("svg", { class: "thread", width, height: origin.height, "aria-hidden": "true" });
    line.append(svg("path", { d: first }), svg("path", { d: second }));
    main.prepend(line);
  };

  const draw = () => { drawLinks(); drawLine(); };
  draw();
  addEventListener("load", draw);
  if (document.fonts) document.fonts.ready.then(draw);
  if (window.ResizeObserver) new ResizeObserver(draw).observe(document.body);
})();
