import streamlit as st

st.set_page_config(page_title="BudgetBuddy", page_icon=":material/account_balance_wallet:",
                   layout="wide", initial_sidebar_state="collapsed")

import ui  # noqa: E402  (must come after set_page_config)
from auth import create_gateway  # noqa: E402
from errors import AppError, AuthError  # noqa: E402
from views import auth_pages, chrome, history, overview, plan, spending, suggestions  # noqa: E402

ui.inject_css()

if "gateway" not in st.session_state:
    try:
        st.session_state["gateway"] = create_gateway(st.secrets)
    except AuthError as exc:
        ui.simple_header()
        ui.alert("error", str(exc))
        st.stop()
gateway = st.session_state["gateway"]

if st.session_state.get("user") is None:
    pages = [st.Page(auth_pages.login_page, title="Log in", url_path="login", default=True)]
else:
    if not gateway.session_alive():
        chrome.logout("Your session expired. Please log in again.")
    try:
        has_profile = st.session_state["service"].has_profile()
    except AppError as exc:
        ui.simple_header()
        ui.alert("error", str(exc))
        if st.button("Try again"):
            st.rerun()
        st.stop()
    if not has_profile:
        pages = [st.Page(auth_pages.welcome_page, title="Welcome", url_path="welcome", default=True)]
    else:
        defs = [("overview", overview.page, "Overview"), ("plan", plan.page, "Plan"),
                ("spending", spending.page, "Spending"), ("suggestions", suggestions.page, "Suggestions"),
                ("history", history.page, "History")]
        pages = [st.Page(fn, title=title, url_path=key, default=(key == "overview")) for key, fn, title in defs]
        ui.PAGES.clear()
        ui.PAGES.update({key: page for (key, _, _), page in zip(defs, pages)})

st.navigation(pages, position="hidden").run()
