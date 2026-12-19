"""Dashboard navigation page."""

from expense_ai.ui.flash import show_flash
from expense_ai.ui.runtime import get_service
from expense_ai.ui.views.dashboard import render

show_flash()
render(get_service())
