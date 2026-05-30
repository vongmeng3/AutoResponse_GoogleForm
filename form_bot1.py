"""
Google Forms Auto-Responder  v2 — Multi-Section Support
=========================================================
Navigates every page/section of a Google Form by simulating
"Next" button clicks, then submits the final page.

Requirements:
    pip install requests beautifulsoup4

Usage:
    python google_forms_autoresponder.py
"""

import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox
import threading
import requests
from bs4 import BeautifulSoup
import random
import string
import time
import re
import json


# ══════════════════════════════════════════════════════════════
#  Random answer generators
# ══════════════════════════════════════════════════════════════

def random_text(min_w=3, max_w=9):
    pool = ["good","great","okay","fine","nice","helpful","clear","easy","fast",
            "useful","amazing","decent","excellent","interesting","informative",
            "engaging","professional","thorough","consistent","reliable"]
    return " ".join(random.choices(pool, k=random.randint(min_w, max_w))).capitalize()

def random_email():
    first = ["user","test","person","alex","sam","jordan","morgan","casey"]
    domains = ["gmail.com","yahoo.com","outlook.com","example.com","mail.com"]
    tag = "".join(random.choices(string.ascii_lowercase + string.digits, k=4))
    return f"{random.choice(first)}{tag}@{random.choice(domains)}"

def random_name():
    fn = ["Alex","Sam","Taylor","Jordan","Morgan","Casey","Riley","Drew","Blake","Quinn"]
    ln = ["Smith","Johnson","Lee","Brown","Davis","Wilson","Moore","Taylor","Clark","Hall"]
    return f"{random.choice(fn)} {random.choice(ln)}"

def random_phone():
    return f"+1{random.randint(200,999)}{random.randint(1000000,9999999)}"

def random_date():
    return f"{random.randint(1,12):02d}/{random.randint(1,28):02d}/{random.randint(1980,2005)}"

def random_number(lo=1, hi=100):
    return str(random.randint(lo, hi))


# ══════════════════════════════════════════════════════════════
#  Form parser — extracts ALL pages from FB_PUBLIC_LOAD_DATA_
# ══════════════════════════════════════════════════════════════

def _extract_load_data(html: str):
    """Return parsed FB_PUBLIC_LOAD_DATA_ list or raise."""
    # The blob may be split across lines; use DOTALL + lazy match up to ];\n
    m = re.search(r"FB_PUBLIC_LOAD_DATA_\s*=\s*(\[[\s\S]+?\]);\s*</script>", html)
    if not m:
        raise ValueError(
            "Could not find FB_PUBLIC_LOAD_DATA_ in page.\n"
            "Make sure the URL is a public Google Form viewform link."
        )
    return json.loads(m.group(1))


def _parse_question(item: list) -> list[dict]:
    """
    Parse one top-level item from form_data into one or more field dicts.
    Returns [] for non-question items (section headers, images, etc.)
    """
    if not isinstance(item, list) or len(item) < 5:
        return []

    title      = item[1] or ""
    qtype      = item[3]       # int: 0=short,1=long,2=radio,3=dropdown,4=checkbox,5=scale,7=radio_grid,8=checkbox_grid
    entry_info = item[4]
    page_break = item[3] == 6  # type 6 = page break / section header

    if page_break or not entry_info or not isinstance(entry_info, list):
        return []

    fields = []
    for entry in entry_info:
        if not isinstance(entry, list) or not entry:
            continue
        entry_id   = entry[0]
        raw_opts   = entry[1] if len(entry) > 1 else []
        is_req     = bool(entry[2]) if len(entry) > 2 else False

        options = []
        scale_low = scale_high = None

        if isinstance(raw_opts, list):
            for opt in raw_opts:
                if isinstance(opt, list) and opt:
                    options.append(opt[0])

        # For linear scale, options are actually the low/high labels;
        # the actual range is stored differently — infer from count
        if qtype == 5 and len(options) >= 2:
            # options[0] = low label, options[-1] = high label
            # range is typically 1-5 or 1-10; detect from raw_opts length
            scale_low  = 1
            scale_high = len(raw_opts) if len(raw_opts) > 1 else 5

        row_label = entry[3] if len(entry) > 3 else title  # for grids, row label

        fields.append({
            "title":       title,
            "row_label":   row_label,
            "type":        qtype,
            "entry_id":    f"entry.{entry_id}",
            "options":     options,
            "required":    is_req,
            "scale_low":   scale_low,
            "scale_high":  scale_high,
        })
    return fields


def parse_all_pages(html: str) -> tuple[list[list[dict]], str, str]:
    """
    Returns:
        pages      – list of pages; each page is a list of field dicts
        submit_url – base URL for POST
        fbzx       – session token
    """
    data      = _extract_load_data(html)
    form_data = data[1][1]       # all items across all pages

    # Segment into pages: a type-6 item (page break) starts a new page
    pages: list[list[dict]] = [[]]
    for item in form_data:
        if isinstance(item, list) and len(item) >= 4 and item[3] == 6:
            pages.append([])   # new page
        else:
            fields = _parse_question(item)
            if fields:
                pages[-1].extend(fields)

    # Remove empty pages
    pages = [p for p in pages if p]

    # submit URL — try several patterns to cover all Google Form URL formats
    submit_url = ""
    # Pattern 1: /forms/d/e/{id}/formResponse  (published/shortened forms)
    m = re.search(r"(https://docs\.google\.com/forms/d/e/[^/\"]+)", html)
    if m:
        submit_url = m.group(1).rstrip("/") + "/formResponse"
    if not submit_url:
        # Pattern 2: /forms/d/{id}/formResponse  (standard forms)
        m = re.search(r"(https://docs\.google\.com/forms/d/[A-Za-z0-9_\-]+)", html)
        if m:
            submit_url = m.group(1).rstrip("/") + "/formResponse"
    if not submit_url:
        # Pattern 3: extract from action= attribute in the HTML
        m = re.search(r'action="(https://docs\.google\.com[^"]+formResponse[^"]*)"', html)
        if m:
            submit_url = m.group(1)
    if not submit_url:
        # Pattern 4: derive from the form_url stored in load data
        m = re.search(r'"(https://docs\.google\.com/forms/[^"]+/viewform)"', html)
        if m:
            submit_url = m.group(1).replace("/viewform", "/formResponse")

    # fbzx token
    fbzx_m = re.search(r'"fbzx":\s*"?(-?\d+)"?', html)
    fbzx   = fbzx_m.group(1) if fbzx_m else str(random.randint(-9_000_000_000_000_000_000,
                                                                 9_000_000_000_000_000_000))
    return pages, submit_url, fbzx


# ══════════════════════════════════════════════════════════════
#  Answer generator
# ══════════════════════════════════════════════════════════════

def generate_answer(field: dict):
    """Return a random answer (str or list[str]) for the given field."""
    qtype   = field["type"]
    options = field["options"]
    tl      = (field["title"] + " " + field.get("row_label","")).lower()

    # ── Multiple choice / radio (2), dropdown (3)
    if qtype in (2, 3):
        return random.choice(options) if options else random_text(1, 3)

    # ── Checkboxes (4) — pick 1 or 2
    if qtype == 4:
        if not options:
            return [random_text(1, 2)]
        k = random.randint(1, min(2, len(options)))
        return random.sample(options, k)

    # ── Linear scale (5)
    if qtype == 5:
        lo = field.get("scale_low") or 1
        hi = field.get("scale_high") or 5
        return str(random.randint(lo, hi))

    # ── Radio grid (7) or Checkbox grid (8) — one answer per row
    if qtype in (7, 8):
        return random.choice(options) if options else "1"

    # ── Short answer (0) / Paragraph (1) — infer from title keywords
    if any(k in tl for k in ("email", "e-mail", "e mail")):
        return random_email()
    if any(k in tl for k in ("phone", "mobile", "contact number", "tel")):
        return random_phone()
    if any(k in tl for k in ("name", "your name", "full name", "first name", "last name")):
        return random_name()
    if any(k in tl for k in ("date", "birthday", "dob", "birth")):
        return random_date()
    if any(k in tl for k in ("age", "how old", "years old")):
        return str(random.randint(18, 65))
    if any(k in tl for k in ("number", "quantity", "count", "score", "amount")):
        return random_number()

    return random_text(3, 10)


# ══════════════════════════════════════════════════════════════
#  Bot — navigates multi-page forms step by step
# ══════════════════════════════════════════════════════════════

class GoogleFormBot:

    HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Referer": "https://docs.google.com/",
        "Origin":  "https://docs.google.com",
    }

    def __init__(self, form_url: str):
        self.form_url   = self._normalize(form_url)
        self.submit_url = ""
        self.fbzx       = ""
        self.pages: list[list[dict]] = []
        self._session   = None

    @staticmethod
    def _normalize(url: str) -> str:
        url = url.strip()
        url = re.sub(r"/edit\b.*$", "/viewform", url)
        url = re.sub(r"/viewform.*$", "/viewform", url)
        if "/viewform" not in url:
            url = url.rstrip("/") + "/viewform"
        return url

    def _new_session(self) -> requests.Session:
        s = requests.Session()
        s.headers.update(self.HEADERS)
        return s

    # ── Fetch & parse ──────────────────────────────────────────

    def fetch(self, log_cb=None) -> int:
        """Load the form and parse all pages. Returns total field count."""
        s    = self._new_session()
        resp = s.get(self.form_url, timeout=15)
        resp.raise_for_status()

        self.pages, self.submit_url, self.fbzx = parse_all_pages(resp.text)

        # Last-resort fallback: derive submit URL directly from the viewform URL
        if not self.submit_url:
            self.submit_url = self.form_url.replace("/viewform", "/formResponse")

        if log_cb:
            log_cb(f"   submit_url = {self.submit_url}")
            total_q = sum(len(p) for p in self.pages)
            log_cb(f"✓ {len(self.pages)} section(s), {total_q} question(s) total")
            for i, page in enumerate(self.pages, 1):
                for f in page:
                    opts = f" → options: {f['options']}" if f["options"] else ""
                    log_cb(f"   [S{i}] ({f['type']}) {f['title']}{opts}")
        return sum(len(p) for p in self.pages)

    # ── One complete submission ────────────────────────────────

    def submit_once(self, log_cb=None) -> bool:
        """
        Submit one full response navigating all sections.
        Returns True on success.
        """
        if not self.pages:
            raise RuntimeError("Form not fetched. Call fetch() first.")
        if not self.submit_url:
            raise RuntimeError(
                "submit_url is empty — the form URL could not be resolved.\n"
                "Try re-fetching or check that the URL is a public Google Form."
            )

        session      = self._new_session()
        page_history = []   # accumulates visited page indices
        draft_id     = None # Google may issue a draft id for multi-page forms

        total_pages = len(self.pages)

        for page_idx, page_fields in enumerate(self.pages):
            is_last = (page_idx == total_pages - 1)

            # Build payload for this page
            payload = {}
            for field in page_fields:
                ans = generate_answer(field)
                if isinstance(ans, list):
                    payload[field["entry_id"]] = ans
                else:
                    payload[field["entry_id"]] = ans

            # pageHistory: comma-separated list of 0-based page indices visited so far
            page_history.append(str(page_idx))
            payload["pageHistory"] = ",".join(page_history)
            payload["fbzx"]        = self.fbzx

            if draft_id:
                payload["draftResponse"] = draft_id

            if is_last:
                # Final submit
                resp = session.post(
                    self.submit_url,
                    data=payload,
                    timeout=15,
                    allow_redirects=True,
                )
                ok = resp.status_code in (200, 302) or "formResponse" in resp.url
                if log_cb:
                    icon = "✓" if ok else "✗"
                    log_cb(f"   {icon} Section {page_idx+1}/{total_pages} submitted (final)")
                return ok
            else:
                # Navigate to next page
                next_url = self.submit_url + "?pageHistory=" + ",".join(page_history)
                resp = session.post(
                    self.submit_url,
                    data=payload,
                    timeout=15,
                    allow_redirects=True,
                )

                if log_cb:
                    log_cb(f"   → Section {page_idx+1}/{total_pages} answered, going next…")

                # Try to extract a draft token from the response (for branching forms)
                if resp.status_code == 200:
                    draft_m = re.search(r'"draftResponse":\s*"([^"]+)"', resp.text)
                    if draft_m:
                        draft_id = draft_m.group(1)

                # Small pause between pages to mimic human navigation
                time.sleep(random.uniform(0.4, 0.9))

        return False  # should not reach here


# ══════════════════════════════════════════════════════════════
#  GUI
# ══════════════════════════════════════════════════════════════

BG       = "#f5f5f5"
DARK     = "#1a1a2e"
GREEN    = "#1D9E75"
GREEN_HV = "#0F6E56"
RED      = "#993C1D"


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Google Forms Auto-Responder  v2")
        self.resizable(False, False)
        self.geometry("580x600")
        self.configure(bg=BG)
        self._bot     : GoogleFormBot | None = None
        self._running : bool = False
        self._build_ui()

    # ── UI construction ───────────────────────────────────────

    def _build_ui(self):
        P = dict(padx=18, pady=5)

        # Header
        hdr = tk.Frame(self, bg=DARK, height=44)
        hdr.pack(fill="x")
        tk.Label(hdr, text="Google Forms Auto-Responder  ·  Multi-Section v2",
                 bg=DARK, fg="#cccccc", font=("Helvetica", 11)).pack(pady=11)

        # URL row
        frm = tk.Frame(self, bg=BG); frm.pack(fill="x", **P)
        tk.Label(frm, text="Google Form URL", bg=BG,
                 font=("Helvetica", 10, "bold")).pack(anchor="w")
        row = tk.Frame(frm, bg=BG); row.pack(fill="x", pady=(4,0))
        self.url_var = tk.StringVar()
        tk.Entry(row, textvariable=self.url_var, font=("Helvetica", 10),
                 width=48, bd=1, relief="solid").pack(side="left", ipady=5, padx=(0,6))
        tk.Button(row, text="Fetch ↺", command=self._fetch,
                  bg="#e0e0e0", relief="flat", padx=10, pady=4,
                  cursor="hand2").pack(side="left")

        ttk.Separator(self).pack(fill="x", padx=18, pady=8)

        # Section info label
        self.info_var = tk.StringVar(value="No form loaded yet.")
        tk.Label(self, textvariable=self.info_var, bg=BG,
                 fg="#444", font=("Helvetica", 9, "italic")).pack(anchor="w", padx=18)

        ttk.Separator(self).pack(fill="x", padx=18, pady=6)

        # Count + delay
        opts = tk.Frame(self, bg=BG); opts.pack(fill="x", **P)

        left = tk.Frame(opts, bg=BG); left.pack(side="left", padx=(0,28))
        tk.Label(left, text="Number of responses", bg=BG,
                 font=("Helvetica", 10, "bold")).pack(anchor="w")
        self.count_var = tk.IntVar(value=50)
        tk.Spinbox(left, from_=1, to=9999, textvariable=self.count_var,
                   width=8, font=("Helvetica", 13), bd=1, relief="solid").pack(anchor="w", pady=4)

        right = tk.Frame(opts, bg=BG); right.pack(side="left")
        tk.Label(right, text="Delay between responses (sec)", bg=BG,
                 font=("Helvetica", 10, "bold")).pack(anchor="w")
        self.delay_var = tk.DoubleVar(value=1.5)
        tk.Spinbox(right, from_=0.0, to=60.0, increment=0.5,
                   textvariable=self.delay_var, format="%.1f",
                   width=8, font=("Helvetica", 13), bd=1, relief="solid").pack(anchor="w", pady=4)

        # Progress
        bar_frm = tk.Frame(self, bg=BG); bar_frm.pack(fill="x", padx=18, pady=(6,2))
        self.progress = ttk.Progressbar(bar_frm, length=544, mode="determinate")
        self.progress.pack()
        self.status_var = tk.StringVar(value="Ready — paste a URL and click Fetch.")
        tk.Label(bar_frm, textvariable=self.status_var, bg=BG,
                 font=("Helvetica", 9), fg="#555").pack(anchor="w", pady=(3,0))

        # Log
        log_frm = tk.Frame(self, bg=BG); log_frm.pack(fill="both", expand=True, padx=18, pady=6)
        tk.Label(log_frm, text="Log", bg=BG, font=("Helvetica", 10, "bold")).pack(anchor="w")
        self.log_box = scrolledtext.ScrolledText(
            log_frm, height=12, font=("Courier", 9),
            state="disabled", relief="solid", bd=1,
            bg="#1e1e1e", fg="#ccffcc", insertbackground="white")
        self.log_box.pack(fill="both", expand=True, pady=(4,0))

        # Run button
        self.run_btn = tk.Button(
            self, text="▶  Start Submitting",
            command=self._toggle,
            bg=GREEN, fg="white",
            font=("Helvetica", 13, "bold"),
            relief="flat", padx=20, pady=10,
            activebackground=GREEN_HV, activeforeground="white",
            cursor="hand2")
        self.run_btn.pack(fill="x", padx=18, pady=(4,16))

    # ── Helpers ───────────────────────────────────────────────

    def _log(self, msg: str):
        """Thread-safe log append."""
        def _do():
            self.log_box.config(state="normal")
            self.log_box.insert("end", msg + "\n")
            self.log_box.see("end")
            self.log_box.config(state="disabled")
        self.after(0, _do)

    def _set_status(self, msg: str):
        self.after(0, lambda: self.status_var.set(msg))

    def _set_progress(self, val: int):
        self.after(0, lambda: self.progress.configure(value=val))

    # ── Actions ───────────────────────────────────────────────

    def _fetch(self):
        url = self.url_var.get().strip()
        if not url:
            messagebox.showwarning("Missing URL", "Please enter a Google Form URL.")
            return
        self._log("⟳ Fetching form structure…")
        self._set_status("Fetching…")

        def do():
            try:
                bot = GoogleFormBot(url)
                total_q = bot.fetch(log_cb=self._log)
                self._bot = bot
                ns = len(bot.pages)
                self.after(0, lambda: self.info_var.set(
                    f"✓ {ns} section(s) detected · {total_q} questions total"))
                self._set_status(f"Form loaded — {ns} section(s), {total_q} questions. Ready.")
                self._log(f"\n✓ Done parsing. {ns} section(s) found.\n")
            except Exception as e:
                self._log(f"✗ Fetch error: {e}")
                self._set_status("Fetch failed — check URL.")
        threading.Thread(target=do, daemon=True).start()

    def _toggle(self):
        if self._running:
            self._running = False
        else:
            self._start()

    def _start(self):
        if self._bot is None or not self._bot.pages:
            messagebox.showwarning("Fetch first",
                                   "Please fetch the form first so sections can be detected.")
            return

        total = self.count_var.get()
        delay = self.delay_var.get()
        self._running = True
        self.progress.configure(maximum=total, value=0)
        self.after(0, lambda: self.run_btn.config(text="■  Stop", bg=RED))

        def worker():
            for i in range(1, total + 1):
                if not self._running:
                    self._log(f"\n⚠ Stopped after {i-1} response(s).")
                    break
                self._log(f"\n[{i}/{total}] Submitting…")
                try:
                    ok = self._bot.submit_once(log_cb=self._log)
                    self._log(f"{'✓' if ok else '✗'} Response {i} complete.")
                except Exception as e:
                    self._log(f"✗ Error on response {i}: {e}")
                self._set_progress(i)
                self._set_status(f"Submitted {i} / {total}")
                if i < total and self._running:
                    time.sleep(delay)

            self._running = False
            self.after(0, lambda: self.run_btn.config(text="▶  Start Submitting", bg=GREEN))
            if self._running is False:
                self._set_status(f"Done — {total} response(s) submitted.")
                self._log(f"\n✓ All {total} response(s) submitted successfully.")

        threading.Thread(target=worker, daemon=True).start()


# ══════════════════════════════════════════════════════════════

if __name__ == "__main__":
    app = App()
    app.mainloop()