"use strict";

const container = document.getElementById("terminal");
const terminal = new Terminal({
  fontFamily: '"Cascadia Mono", Consolas, "Microsoft YaHei UI", monospace',
  fontSize: 15,
  scrollback: 5000,
  cursorBlink: true,
  disableStdin: true,
  windowsPty: { backend: "conpty" },
  minimumContrastRatio: 4.5,
});
const fit = new FitAddon.FitAddon();
terminal.loadAddon(fit);
terminal.open(container);

new QWebChannel(qt.webChannelTransport, ({ objects: { terminalBridge: bridge } }) => {
  let generation = 0;

  bridge.theme_changed.connect(colors => {
    terminal.options.theme = colors;
    container.style.visibility = "visible";
  });
  terminal.onData(text => bridge.send_input(generation, text));
  terminal.onResize(({ cols, rows }) => bridge.resize_terminal(generation, cols, rows));
  terminal.attachCustomKeyEventHandler(event => {
    if (!event.ctrlKey || !event.shiftKey || !["KeyC", "KeyV"].includes(event.code)) {
      return true;
    }
    event.preventDefault();
    if (event.type === "keydown") {
      if (event.code === "KeyC" && terminal.hasSelection()) {
        bridge.copy_selection(terminal.getSelection());
      } else if (event.code === "KeyV" && !terminal.options.disableStdin) {
        bridge.paste_clipboard(generation);
      }
    }
    return false;
  });

  bridge.reset_display.connect(id => {
    generation = id;
    terminal.options.disableStdin = true;
    terminal.reset();
    fit.fit();
  });
  bridge.enable_input.connect((id, enabled) => {
    if (id === generation) {
      terminal.options.disableStdin = !enabled;
    }
  });
  bridge.focus_terminal.connect(id => {
    if (id === generation && !terminal.options.disableStdin) {
      terminal.focus();
    }
  });
  bridge.render_output.connect((id, encoded) => {
    if (id === generation) {
      const bytes = Uint8Array.from(atob(encoded), char => char.charCodeAt(0));
      terminal.write(bytes, () => bridge.output_rendered(id));
    }
  });
  bridge.paste_text.connect((id, text) => {
    if (id === generation && !terminal.options.disableStdin) {
      terminal.focus();
      terminal.paste(text);
    }
  });

  const resize = new ResizeObserver(() => {
    if (container.clientWidth && container.clientHeight) {
      fit.fit();
    }
  });
  resize.observe(container);
  fit.fit();
  bridge.ready(terminal.cols, terminal.rows);
});
