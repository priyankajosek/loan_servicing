"""
Download official RBI Master Directions from rbi.org.in and save them as
clean text files in rbi_docs/ (used later as the chatbot's knowledge base).

Run again whenever RBI updates the directions:
    python scripts/fetch_rbi_docs.py
"""

import re
from datetime import date
from pathlib import Path

import requests
from bs4 import BeautifulSoup

OUT_DIR = Path("rbi_docs")

# file name -> RBI Master Direction page id
DOCUMENTS = {
    "nbfc_responsible_business_conduct_directions_2025": 12942,
    "nbfc_income_recognition_asset_classification_directions_2025": 12948,
}

# We read the HTML page on www.rbi.org.in because it has the full official text.
# The PDF versions are on rbidocs.rbi.org.in, which blocks scripts with a captcha.
PAGE_URL = "https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id={}"


def fetch_direction_text(page_id):
    """Download one RBI page and return just the Directions' text, cleaned up."""
    resp = requests.get(PAGE_URL.format(page_id), timeout=60,
                        headers={"User-Agent": "Mozilla/5.0 (loan-servicing-demo)"})
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    # The direction's text sits in the main content table; drop menus/scripts
    for tag in soup(["script", "style", "nav", "header", "footer"]):
        tag.decompose()
    text = soup.get_text("\n")

    # Keep only the part from the title of the Directions onwards
    start = text.find("Reserve Bank of India (Non-Banking Financial Companies")
    text = text[start:] if start != -1 else text

    # Tidy whitespace: collapse extra spaces inside each line, and 3+ blank lines into one
    lines = [" ".join(line.split()) for line in text.splitlines()]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)

    # Drop the website's year-archive menu and "Back to previous page" at the end
    text = re.sub(r"\n+(20\d\d\n+)+Archives[\s\S]*$", "", text)
    return text.strip()


def main():
    OUT_DIR.mkdir(exist_ok=True)
    for name, page_id in DOCUMENTS.items():
        text = fetch_direction_text(page_id)
        # Record where and when the text came from, so we know how current it is
        header = (f"Source: {PAGE_URL.format(page_id)}\n"
                  f"Downloaded on: {date.today().isoformat()}\n\n")
        path = OUT_DIR / f"{name}.txt"
        path.write_text(header + text, encoding="utf-8")
        print(f"Saved {path} ({len(text):,} characters)")


if __name__ == "__main__":
    main()
