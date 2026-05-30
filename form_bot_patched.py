"""
Google Forms Auto-Responder
============================
Automatically submits random responses to any Google Form.

Requirements:
    pip install requests beautifulsoup4 tkinter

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


# ─── Random answer generators ───────────────────────────────────────────────

def random_text(min_words=2, max_words=8):
    words = ["good", "great", "okay", "fine", "nice", "helpful", "clear",
             "easy", "fast", "useful", "amazing", "decent", "excellent",
             "interesting", "informative", "engaging", "well", "very", "quite"]
    return " ".join(random.choices(words, k=random.randint(min_words, max_words))).capitalize()

def random_email():
    names = ["user", "test", "person", "respondent", "john", "jane", "alex"]
    domains = ["gmail.com", "yahoo.com", "outlook.com", "example.com"]
    rand_str = "".join(random.choices(string.ascii_lowercase + string.digits, k=4))
    return f"{random.choice(names)}{rand_str}@{random.choice(domains)}"

def random_name():
    first = ["Alex", "Sam", "Taylor", "Jordan", "Morgan", "Casey", "Riley", "Drew"]
    last = ["Smith", "Johnson", "Lee", "Brown", "Davis", "Wilson", "Moore", "Taylor"]
    return f"{random.choice(first)} {random.choice(last)}"

def random_phone():
    return f"+1{random.randint(200,999)}{random.randint(1000000,9999999)}"

def random_date():
    year = random.randint(1980, 2005)
    month = random.randint(1, 12)
    day = random.randint(1, 28)
    return f"{month:02d}/{day:02d}/{year}"


# ─── Form parser & submitter ────────────────────────────────────────────────

class GoogleFormBot:
    def __init__(self, form_url: str):
        self.form_url = self._normalize_url(form_url)
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            )
        })
        self.fields = []
        self.submit_url = ""
        self.fb_zx = ""

    def _normalize_url(self, url: str) -> str:
        """Convert any Google Form URL to viewform URL."""
        url = url.strip()
        url = re.sub(r"/edit.*$", "/viewform", url)
        if not url.endswith("/viewform"):
            url = url.rstrip("/") + "/viewform"
        return url

    def fetch_form(self) -> list[dict]:
        """Fetch the form and parse all question fields."""
        resp = self.session.get(self.form_url, timeout=15)
        resp.raise_for_status()
        html = resp.text

        # Extract the FB_PUBLIC_LOAD_DATA_ JSON blob
        match = re.search(r"FB_PUBLIC_LOAD_DATA_\s*=\s*(\[.+?\]);\s*</script>", html, re.DOTALL)
        if not match:
            raise ValueError("Could not find form data. Is this a valid Google Form URL?")

        raw = match.group(1)
        data = json.loads(raw)

        # The form definition is at data[1][1]
        form_data = data[1][1]

        fields = []
        for item in form_data:
            if not isinstance(item, list) or len(item) < 5:
                continue
            title = str(item[1] or "")  # Question title
            description = item[2] if len(item) > 2 else ""
            question_type = item[3]
            entry_info = item[4]

            if not entry_info or not isinstance(entry_info, list):
                continue

            for entry in entry_info:
                if not isinstance(entry, list):
                    continue
                entry_id = entry[0]
                field_options = entry[1] if len(entry) > 1 and entry[1] is not None else []
                is_required = entry[2] if len(entry) > 2 else 0

                field = {
                    "title": title,
                    "description": description,
                    "type": question_type,
                    "entry_id": f"entry.{entry_id}",
                    "options": [opt[0] for opt in field_options if isinstance(opt, list) and opt] if field_options else [],
                    "required": bool(is_required),
                }
                fields.append(field)

        self.fields = fields
        self.submit_url = self.form_url.replace("/viewform", "/formResponse")

        # Extract fbzx token for session
        fbzx_match = re.search(r'"fbzx":\s*"?(-?\d+)"?', html)
        self.fb_zx = fbzx_match.group(1) if fbzx_match else str(random.randint(-9e18, 9e18))

        return fields

    def _generate_answer(self, field: dict) -> str:
        """Generate a random answer appropriate for the field type."""
        qtype = field["type"]
        options = field.get("options") or []
        title_lower = str(field.get("title") or "").lower()

        # Multiple choice / radio (type 2) or checkboxes (type 4) or dropdown (type 3)
        if qtype in (2, 3, 4) and options:
            if qtype == 4:
                # Checkboxes: pick 1–2 random options
                count = random.randint(1, min(2, len(options)))
                return random.sample(options, count)
            return random.choice(options)

        # Linear scale (type 5)
        if qtype == 5:
            low = field.get("low", 1)
            high = field.get("high", 5)
            return str(random.randint(low, high))

        # Grid (type 7 or 8) – answered per row
        if qtype in (7, 8):
            return random.choice(options) if options else "1"

        # Short / long text (type 0 or 1) — infer from title
        if "email" in title_lower:
            return random_email()
        if "phone" in title_lower or "number" in title_lower:
            return random_phone()
        if "name" in title_lower:
            return random_name()
        if "date" in title_lower or "birthday" in title_lower:
            return random_date()
        if "age" in title_lower:
            return str(random.randint(18, 65))

        # Default: random sentence
        return random_text(3, 10)

    def build_payload(self) -> dict:
        """Build a form submission payload with random answers."""
        payload = {"fbzx": self.fb_zx, "pageHistory": "0"}
        for field in self.fields:
            answer = self._generate_answer(field)
            if isinstance(answer, list):
                payload[field["entry_id"]] = answer
            else:
                payload[field["entry_id"]] = answer
        return payload

    def submit_once(self) -> bool:
        """Submit one response. Returns True on success."""
        payload = self.build_payload()
        resp = self.session.post(self.submit_url, data=payload, timeout=15,
                                 allow_redirects=True)
        # Google redirects to /formResponse?... on success
        return resp.status_code in (200, 302) or "formResponse" in resp.url


# ─── GUI ────────────────────────────────────────────────────────────────────

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Google Forms Auto-Responder")
        self.resizable(False, False)
        self.geometry("560x560")
        self.configure(bg="#f5f5f5")
        self._build_ui()
        self._bot = None
        self._running = False

    def _build_ui(self):
        pad = {"padx": 18, "pady": 6}

        # ── Header
        header = tk.Frame(self, bg="#1a1a2e", height=44)
        header.pack(fill="x")
        tk.Label(header, text="Google Forms Auto-Responder",
                 bg="#1a1a2e", fg="#cccccc", font=("Helvetica", 12)).pack(pady=11)

        # ── URL
        frm = tk.Frame(self, bg="#f5f5f5")
        frm.pack(fill="x", **pad)
        tk.Label(frm, text="Google Form URL", bg="#f5f5f5",
                 font=("Helvetica", 10, "bold")).pack(anchor="w")
        row = tk.Frame(frm, bg="#f5f5f5")
        row.pack(fill="x", pady=(4, 0))
        self.url_var = tk.StringVar()
        tk.Entry(row, textvariable=self.url_var, font=("Helvetica", 11),
                 width=46, bd=1, relief="solid").pack(side="left", ipady=5, padx=(0, 6))
        tk.Button(row, text="Fetch ↺", command=self._fetch,
                  bg="#e0e0e0", relief="flat", padx=10, pady=4).pack(side="left")

        ttk.Separator(self).pack(fill="x", padx=18, pady=8)

        # ── Count + delay
        opts = tk.Frame(self, bg="#f5f5f5")
        opts.pack(fill="x", **pad)
        left = tk.Frame(opts, bg="#f5f5f5")
        left.pack(side="left", padx=(0, 24))
        tk.Label(left, text="Number of responses", bg="#f5f5f5",
                 font=("Helvetica", 10, "bold")).pack(anchor="w")
        self.count_var = tk.IntVar(value=50)
        tk.Spinbox(left, from_=1, to=9999, textvariable=self.count_var,
                   width=8, font=("Helvetica", 13), bd=1, relief="solid").pack(anchor="w", pady=4)

        right = tk.Frame(opts, bg="#f5f5f5")
        right.pack(side="left")
        tk.Label(right, text="Delay between submissions (sec)", bg="#f5f5f5",
                 font=("Helvetica", 10, "bold")).pack(anchor="w")
        self.delay_var = tk.DoubleVar(value=1.5)
        tk.Spinbox(right, from_=0.0, to=30.0, increment=0.5,
                   textvariable=self.delay_var,
                   width=8, font=("Helvetica", 13), bd=1, relief="solid",
                   format="%.1f").pack(anchor="w", pady=4)

        # ── Progress bar
        bar_frm = tk.Frame(self, bg="#f5f5f5")
        bar_frm.pack(fill="x", padx=18)
        self.progress = ttk.Progressbar(bar_frm, length=524, mode="determinate")
        self.progress.pack()
        self.status_var = tk.StringVar(value="Ready. Paste a URL and click Fetch.")
        tk.Label(bar_frm, textvariable=self.status_var, bg="#f5f5f5",
                 font=("Helvetica", 9), fg="#666").pack(anchor="w", pady=(3, 0))

        # ── Log
        log_frm = tk.Frame(self, bg="#f5f5f5")
        log_frm.pack(fill="both", expand=True, padx=18, pady=8)
        tk.Label(log_frm, text="Log", bg="#f5f5f5",
                 font=("Helvetica", 10, "bold")).pack(anchor="w")
        self.log = scrolledtext.ScrolledText(log_frm, height=10, font=("Courier", 9),
                                             state="disabled", relief="solid", bd=1, bg="#1e1e1e",
                                             fg="#ccffcc", insertbackground="white")
        self.log.pack(fill="both", expand=True, pady=(4, 0))

        # ── Run button
        self.run_btn = tk.Button(self, text="▶  Start Submitting",
                                 command=self._toggle,
                                 bg="#1D9E75", fg="white",
                                 font=("Helvetica", 13, "bold"),
                                 relief="flat", padx=20, pady=10,
                                 activebackground="#0F6E56", activeforeground="white",
                                 cursor="hand2")
        self.run_btn.pack(fill="x", padx=18, pady=(0, 16))

    # ── Actions

    def _log(self, msg: str):
        self.log.config(state="normal")
        self.log.insert("end", msg + "\n")
        self.log.see("end")
        self.log.config(state="disabled")

    def _fetch(self):
        url = self.url_var.get().strip()
        if not url:
            messagebox.showwarning("Missing URL", "Please enter a Google Form URL.")
            return
        self._log("⟳ Fetching form…")
        self.status_var.set("Fetching form fields…")

        def do_fetch():
            try:
                bot = GoogleFormBot(url)
                fields = bot.fetch_form()
                self._bot = bot
                self._log(f"✓ Found {len(fields)} question(s):")
                for f in fields:
                    opts_str = f", options: {f['options']}" if f["options"] else ""
                    self._log(f"  · [{f['type']}] {f['title']}{opts_str}")
                self.status_var.set(f"Form loaded — {len(fields)} questions detected. Ready to submit.")
            except Exception as e:
                self._log(f"✗ Error: {e}")
                self.status_var.set("Fetch failed. Check the URL.")

        threading.Thread(target=do_fetch, daemon=True).start()

    def _toggle(self):
        if self._running:
            self._running = False
        else:
            self._start()

    def _start(self):
        if self._bot is None:
            messagebox.showwarning("Fetch first", "Please fetch the form before submitting.")
            return
        total = self.count_var.get()
        delay = self.delay_var.get()
        self._running = True
        self.run_btn.config(text="■  Stop", bg="#993C1D")
        self.progress["maximum"] = total
        self.progress["value"] = 0

        def worker():
            for i in range(1, total + 1):
                if not self._running:
                    self._log(f"⚠ Stopped after {i-1} submissions.")
                    break
                try:
                    ok = self._bot.submit_once()
                    icon = "✓" if ok else "✗"
                    self._log(f"[{i}/{total}] {icon} Response submitted")
                except Exception as e:
                    self._log(f"[{i}/{total}] ✗ Error: {e}")
                self.progress["value"] = i
                self.status_var.set(f"Submitted {i} / {total}")
                if i < total:
                    time.sleep(delay)
            self._running = False
            self.run_btn.config(text="▶  Start Submitting", bg="#1D9E75")
            self.status_var.set(f"Done! {total} responses submitted.")
            self._log(f"\n✓ All {total} responses submitted successfully.")

        threading.Thread(target=worker, daemon=True).start()


if __name__ == "__main__":
    app = App()
    app.mainloop()