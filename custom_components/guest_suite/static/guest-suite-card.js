/* Guest Suite card: register a guest, copy or share their link, change or cancel a stay. */
const CSS = `
[hidden]{display:none!important}
ha-card{padding:16px;display:block}
h2{margin:0 0 12px;font-size:20px;font-weight:600}
h3{margin:20px 0 8px;font-size:15px;font-weight:600;color:var(--secondary-text-color)}
form{display:grid;grid-template-columns:1fr 1fr;gap:12px}
label{display:block;font-size:14px;color:var(--secondary-text-color);min-width:0}
.wide{grid-column:1/-1}
input,textarea{display:block;width:100%;box-sizing:border-box;margin-top:4px;min-height:44px;padding:8px 12px;font:inherit;font-size:16px;color:var(--primary-text-color);background:var(--secondary-background-color);border:1px solid var(--divider-color);border-radius:10px}
textarea{min-height:64px;resize:vertical}
button{min-height:44px;padding:8px 16px;font:inherit;font-size:15px;font-weight:600;border-radius:22px;border:1px solid var(--divider-color);background:none;color:var(--primary-text-color);cursor:pointer}
button.main{background:var(--primary-color);border-color:var(--primary-color);color:var(--text-primary-color,#fff)}
button.bad{color:var(--error-color)}
button:disabled{opacity:.5;cursor:default}
.check{display:flex;align-items:center;gap:12px;min-height:44px;font-size:16px;color:var(--primary-text-color)}
.check input{width:22px;height:22px;min-height:0;margin:0;flex:none;accent-color:var(--primary-color)}
.acts{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
.stay{border:1px solid var(--divider-color);border-radius:14px;padding:12px 14px;margin-bottom:10px;overflow-wrap:anywhere}
.stay b{font-size:16px}
.soft{color:var(--secondary-text-color);font-size:14px}
.err{color:var(--error-color);margin-top:10px}
.ok{margin-top:10px}
summary{cursor:pointer;min-height:32px;color:var(--secondary-text-color);font-size:14px}
details{grid-column:1/-1}
details>div{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:8px}
`;

class GuestSuiteCard extends HTMLElement {
  static getStubConfig() { return {}; }
  static getGridOptions() { return { columns: 12, rows: "auto" }; }
  setConfig(config) { this._config = config || {}; }
  getCardSize() { return 6; }

  set hass(hass) {
    this._hass = hass;
    if (this.shadowRoot) return;
    this.attachShadow({ mode: "open" });
    const style = document.createElement("style");
    style.textContent = CSS;
    this._card = document.createElement("ha-card");
    this.shadowRoot.append(style, this._card);
    this._edit = null;
    this._build();
    this._load();
  }
  connectedCallback() {
    this._timer = setInterval(() => this._load(), 60000);
    if (this.shadowRoot) this._load();
  }
  disconnectedCallback() { clearInterval(this._timer); }

  _el(tag, props = {}, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(props)) {
      if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
      else if (k === "class") n.className = v;
      else if (v === true) n.setAttribute(k, "");
      else if (v !== undefined && v !== null && v !== false) n.setAttribute(k, v);
    }
    n.append(...kids.filter(Boolean));
    return n;
  }
  async _call(service, data = {}) {
    const r = await this._hass.callWS({ type: "call_service", domain: "guest_suite", service, service_data: data, return_response: true });
    return r.response;
  }
  _day(offset, from) {
    const d = from ? new Date(from + "T12:00:00") : new Date();
    d.setDate(d.getDate() + offset);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  }

  _build() {
    const e = this._el.bind(this);
    const s = this._edit;
    const field = (label, name, props = {}, cls = "") => e("label", { class: cls }, label, e("input", { name, ...props }));
    const notes = e("textarea", { name: "notes" });
    notes.value = s ? s.notes : "";
    const message = e("textarea", { name: "message", maxlength: 2000, placeholder: "Shows at the top of their page" });
    message.value = s ? s.message || "" : "";
    this._form = e("form", { onsubmit: (ev) => this._submit(ev) },
      field("Who is staying?", "guest_name", { required: true, maxlength: 100, autocomplete: "off", value: s?.guest_name }, "wide"),
      field("Arriving", "check_in", { type: "date", required: true, value: s?.check_in || this._day(0) }),
      field("Leaving", "check_out", { type: "date", required: true, value: s?.check_out || this._day(1) }),
      field("How many guests", "num_guests", { type: "number", min: 1, max: 30, inputmode: "numeric", value: s?.num_guests || 1 }),
      field("Phone (optional)", "phone", { type: "tel", autocomplete: "off", value: s?.phone }),
      (this._door = e("label", { class: "wide check", hidden: !this._locks?.length }, this._tick = e("input", { type: "checkbox", name: "lock_access", checked: !!s?.lock_access }), e("span", {}, this._lockText()))),
      e("label", { class: "wide" }, "Message for this guest (optional)", message),
      e("details", { open: !!s }, e("summary", {}, "Times and private notes"), e("div", {},
        field("Link starts at", "check_in_time", { type: "time", value: s?.check_in_time }),
        field("Link stops at", "check_out_time", { type: "time", value: s?.check_out_time }),
        e("label", { class: "wide" }, "Private notes, only you see these", notes))),
      e("div", { class: "wide acts" },
        (this._save = e("button", { class: "main", type: "submit" }, s ? "Save changes" : "Register and get link")),
        s && e("button", { type: "button", onclick: () => { this._edit = null; this._build(); } }, "Never mind")));
    const arrive = this._form.elements.check_in, leave = this._form.elements.check_out;
    arrive.addEventListener("change", () => {
      if (arrive.value && leave.value <= arrive.value) leave.value = this._day(1, arrive.value);
    });
    this._note = e("div", { role: "status" });
    this._list = this._list || e("div");
    this._house = this._house || this._houseNotes();
    this._card.replaceChildren(
      e("h2", {}, s ? `Change ${s.guest_name}'s stay` : this._config.title || "Register a guest"), this._form, this._note, this._list, this._house);
  }

  _lockText() { return `Can unlock: ${(this._locks || []).join(", ")}`; }

  // One note for everybody, such as the Wi-Fi password.
  _houseNotes() {
    const e = this._el.bind(this);
    this._text = e("textarea", { rows: 5, maxlength: 4000, placeholder: "Wi-Fi: network name\nPassword: the password\nCheck-out: leave the towels in the hamper", "aria-label": "Notes for every guest" });
    const done = e("div", { role: "status" });
    const save = e("button", { class: "main", onclick: async () => {
      save.disabled = true;
      try {
        await this._hass.callService("guest_suite", "house_notes", { text: this._text.value.trim() });
        this._saved = this._text.value = this._text.value.trim();
        done.className = "ok"; done.textContent = "Saved. Every guest sees this during their stay.";
      } catch (err) { done.className = "err"; done.textContent = err?.message || "That didn't work. Try again."; }
      save.disabled = false;
    } }, "Save notes");
    return e("div", {}, e("h3", {}, "Notes for every guest"),
      e("div", { class: "soft" }, "Write one per line. Wi-Fi, password and code lines get a Copy button."), this._text, e("div", { class: "acts" }, save), done);
  }

  _say(text, bad) { text = text.replace(/^Validation error: /, ""); this._note.className = bad ? "err" : "ok"; this._note.textContent = text; }

  async _submit(ev) {
    ev.preventDefault();
    const data = {};
    for (const [k, v] of new FormData(this._form)) {
      if (k.endsWith("_time") && !v) continue;
      data[k] = k === "num_guests" ? Number(v) || 1 : v.trim();
    }
    data.lock_access = this._tick.checked;
    this._save.disabled = true;
    const editing = this._edit;
    try {
      const stay = await this._call(editing ? "update" : "register", editing ? { stay_id: editing.id, ...data } : data);
      this._edit = null;
      this._build();
      this._say(editing ? "Saved. The guest's link stays the same." : `Registered ${stay.guest_name}. The link is below.`);
      await this._load();
    } catch (err) {
      this._say(err?.message || "That didn't work. Try again.", true);
    } finally { this._save.disabled = false; }
  }

  async _load() {
    if (!this._hass || !this._list) return;
    try {
      const { stays, house_notes, locks } = await this._call("list");
      this._locks = locks || [];
      this._door.hidden = !this._locks.length;
      this._door.lastElementChild.textContent = this._lockText();
      // Don't overwrite what is being typed.
      if (this._saved === undefined || this._text.value === this._saved) this._saved = this._text.value = house_notes;
      const text = JSON.stringify(stays);
      if (text === this._last) return;
      this._last = text;
      this._list.replaceChildren(...(stays.length ? [this._el("h3", {}, "Current and coming stays"), ...stays.map((s) => this._stay(s))] : []));
    } catch (err) {
      this._last = null;
      this._list.replaceChildren(this._el("div", { class: "err" }, err?.message || "Can't load the stays right now."));
    }
  }

  _stay(s) {
    const e = this._el.bind(this);
    const fmt = (iso, allDay) => new Intl.DateTimeFormat("en-US", { weekday: "short", month: "short", day: "numeric", ...(allDay ? {} : { hour: "numeric", minute: "2-digit" }), timeZone: this._hass.config.time_zone }).format(new Date(iso));
    const copy = e("button", { class: "main", onclick: async () => {
      try { await navigator.clipboard.writeText(s.link); copy.textContent = "Copied"; }
      catch { link.hidden = false; link.select(); copy.textContent = "Copy it from the box"; }
      setTimeout(() => (copy.textContent = "Copy link"), 2500);
    } }, "Copy link");
    const link = e("input", { readonly: true, value: s.link, hidden: true, "aria-label": "Guest link" });
    const share = navigator.share && e("button", { onclick: () => navigator.share({
      title: "Your suite", text: `Hi ${s.guest_name}, here is everything for your stay. Open it and add it to your home screen. It works until ${fmt(s.expires)}.`, url: s.link }).catch(() => {}) }, "Share");
    // A second tap confirms, as some app browsers block confirm boxes.
    const cancel = e("button", { class: "bad", onclick: async () => {
      if (!cancel.dataset.sure) {
        cancel.dataset.sure = "1"; cancel.textContent = "Tap again to cancel";
        setTimeout(() => { delete cancel.dataset.sure; cancel.textContent = "Cancel stay"; }, 4000);
        return;
      }
      cancel.disabled = true;
      try {
        const r = await this._call("cancel", { stay_id: s.id });
        this._say(r.calendar_event_removed ? "Cancelled. The link no longer works." : "The link no longer works, but the booking is still on the calendar. Remove it there.", !r.calendar_event_removed);
      } catch (err) { this._say(err?.message || "That didn't work. Try again.", true); }
      this._last = null; this._load();
    } }, "Cancel stay");
    return e("div", { class: "stay" },
      e("b", {}, s.guest_name), e("div", { class: "soft" }, `${s.status === "active" ? "Here now" : "Coming"} · ${s.num_guests} guest${s.num_guests === 1 ? "" : "s"}${s.phone ? " · " + s.phone : ""}`),
      e("div", { class: "soft" }, `Link works ${fmt(s.starts, s.check_in_time === "00:00")} to ${fmt(s.expires, s.check_out_time === "23:59")}`),
      this._locks?.length && e("div", { class: "soft" }, s.lock_access ? this._lockText() : `Can't unlock: ${this._locks.join(", ")}`),
      s.message && e("div", { class: "soft" }, `Message: ${s.message}`),
      s.notes && e("div", { class: "soft" }, `Private: ${s.notes}`), link,
      e("div", { class: "acts" }, copy, share, e("button", { onclick: () => { this._edit = s; this._build(); this._card.scrollIntoView({ block: "start" }); } }, "Change or message"), cancel));
  }
}
if (!customElements.get("guest-suite-card")) {
  customElements.define("guest-suite-card", GuestSuiteCard);
  (window.customCards = window.customCards || []).push({ type: "guest-suite-card", name: "Guest Suite", description: "Register guests and share their links" });
}
