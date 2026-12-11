"""Spa menu PDF metadata and opening hours."""

from core.config import MENU_FILE_URL_PREFIX

# Staff upload the PDF to menus/ with this download token (README, Spa menu).
SPA_PDF = {
    "url": MENU_FILE_URL_PREFIX + "thambili-bay-spa-menu.pdf?alt=media&token=5a4f5479-e0e1-49e1-902f-a4c071ac8b83",
    "name": "Thambili Bay - Spa menu.pdf",
}
SPA_HOURS = "every day from 9:00 am to 8:00 pm (the last treatment starts at 7:00 pm)"
