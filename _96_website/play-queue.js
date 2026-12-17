/* A single ordered list drives transport, autoplay and the queue panel. */
(() => {
  class PlaybackQueue {
    constructor(matchingIds, arrange) {
      this.matchingIds = matchingIds;
      this.arrange = arrange;
      this.reset();
    }

    reset() {
      this.current = null;
      this.items = [];
      this.history = [];
      this.heard = new Set();
      this.automatic = true;
      this.sort = 'order';
    }

    refresh() {
      if (!this.automatic) return;
      const matching = [...new Set(this.matchingIds())].filter(id => id !== this.current);
      let available = matching.filter(id => !this.heard.has(id));
      // Keep continuous catalogue playback, with one play per match in a pass.
      if (!available.length && matching.length) {
        this.heard = new Set(this.current ? [this.current] : []);
        available = matching;
      }
      this.items = this.arrange(available, this.sort);
    }

    selected(id) {
      if (this.current === id) return;
      if (this.current) this.history.push(this.current);
      this.current = id;
      this.heard.add(id);
      this.items = this.items.filter(item => item !== id);
      if (!this.items.length) this.refresh();
    }

    previous() {
      const id = this.history.pop();
      if (!id) return null;
      this.items = [this.current, ...this.items.filter(item => item !== id && item !== this.current)];
      this.current = id;
      this.heard.add(id);
      return id;
    }

    useCatalogue() {
      this.automatic = true;
      this.heard = new Set(this.current ? [this.current] : []);
      if (this.sort === 'custom') this.sort = 'order';
      this.refresh();
    }

    clear() {
      this.automatic = false;
      this.sort = 'custom';
      this.items = [];
    }

    restore(items) {
      this.clear();
      this.items = [...new Set(items)].filter(id => id !== this.current);
    }

    queueNext(id) {
      if (id === this.current || this.items[0] === id) return false;
      this.automatic = false;
      this.sort = 'custom';
      this.items = [id, ...this.items.filter(item => item !== id)];
      return true;
    }

    remove(id) {
      if (!this.items.includes(id)) return;
      this.automatic = false;
      this.items = this.items.filter(item => item !== id);
    }

    move(id, position) {
      const from = this.items.indexOf(id);
      if (from < 0 || position === from || position < 0 || position >= this.items.length) return false;
      this.automatic = false;
      this.sort = 'custom';
      this.items.splice(from, 1);
      this.items.splice(position, 0, id);
      return true;
    }

    sortBy(order) {
      this.sort = order;
      this.items = this.arrange(this.items, order);
    }
  }

  // Capture just the grip. The rest of the list still scrolls on a phone.
  function bindReorder(list, onMove) {
    let drag;
    function paintDrop() {
      const rows = [...list.children].filter(row => row !== drag.row && row.dataset.queueId);
      drag.position = rows.findIndex(row => {
        const rect = row.getBoundingClientRect();
        return drag.y < rect.top + rect.height / 2;
      });
      if (drag.position < 0) drag.position = rows.length;
      drag.marker?.removeAttribute('data-drop');
      drag.marker = rows[drag.position] || rows.at(-1);
      if (drag.marker) drag.marker.dataset.drop = drag.position < rows.length ? 'before' : 'after';
    }
    function scrollAtEdge() {
      if (!drag || !list.isConnected) return;
      const area = list.getBoundingClientRect();
      const margin = Math.min(38, area.height / 4);
      const before = list.scrollTop;
      if (drag.y < area.top + margin) list.scrollTop -= 8;
      else if (drag.y > area.bottom - margin) list.scrollTop += 8;
      if (before !== list.scrollTop) paintDrop();
      drag.frame = requestAnimationFrame(scrollAtEdge);
    }
    list.addEventListener('pointerdown', event => {
      const grip = event.target.closest('[data-queue-grip]');
      if (!grip || event.button !== 0 || drag) return;
      const row = grip.closest('[data-queue-id]');
      drag = {row, grip, pointer: event.pointerId, start: event.clientY, y: event.clientY};
      grip.setPointerCapture(event.pointerId);
    });
    list.addEventListener('pointermove', event => {
      if (drag?.pointer !== event.pointerId) return;
      drag.y = event.clientY;
      if (!drag.frame && Math.abs(drag.y - drag.start) < 5) return;
      if (!drag.frame) {
        drag.row.classList.add('is-dragging');
        drag.frame = requestAnimationFrame(scrollAtEdge);
      }
      paintDrop();
    });
    function finish(event, commit) {
      if (drag?.pointer !== event.pointerId) return;
      const move = drag;
      drag = null;
      cancelAnimationFrame(move.frame);
      move.row.classList.remove('is-dragging');
      move.marker?.removeAttribute('data-drop');
      if (commit && move.frame) onMove(move.row.dataset.queueId, move.position);
    }
    list.addEventListener('pointerup', event => finish(event, true));
    list.addEventListener('pointercancel', event => finish(event, false));
    list.addEventListener('lostpointercapture', event => finish(event, false));
  }

  window.GBRPlayQueue = {PlaybackQueue, bindReorder};
})();
