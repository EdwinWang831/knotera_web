/* A source passage leaving view may release its pinned answer. Only source
   navigation arms this; answer interaction delays it, and reopening is manual. */
(function (root) {
  'use strict';
  function create(options) {
    const clock = options.clock || {now: () => Date.now(), set: (f, ms) => setTimeout(f, ms), clear: id => clearTimeout(id)};
    const dwell = 350, idle = 1200, margin = 32;
    let id = null, seen = false, pending = false, timer = null, quietUntil = 0;
    const cancel = () => { if (timer !== null) clock.clear(timer); timer = null; };
    const visible = () => {
      const view = options.viewport();
      return options.ranges(id).some(r => r.bottom >= view.top - margin && r.top <= view.bottom + margin);
    };
    function sync() {
      const next = options.current();
      if (next !== id) { cancel(); id = next; seen = false; pending = false; }
      if (id && visible()) { seen = true; pending = false; cancel(); }
      return id;
    }
    const schedule = ms => { cancel(); timer = clock.set(attempt, ms); };
    function attempt() {
      timer = null;
      if (!sync() || !pending) return;
      const remaining = quietUntil - clock.now();
      if (remaining > 0 || options.blocked()) { schedule(Math.max(250, remaining)); return; }
      const closing = id;
      pending = false;
      options.collapse(closing);
      sync();
    }
    function sourceMoved() {
      if (!sync() || !seen || visible()) return;
      pending = true;
      schedule(dwell);
    }
    function interact() {
      quietUntil = clock.now() + idle;
      if (pending) schedule(idle);
    }
    return {sync, sourceMoved, interact};
  }
  const api = {create};
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.KnoteraQuestionFollow = api;
})(typeof window !== 'undefined' ? window : globalThis);
