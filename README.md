# BudgetBuddy
#BudgetBuddy helps people improve their financial problems by tracking where your money goes, and suggests where the money should be spent

# BudgetBuddy on Streamlit + Supabase

## 1. Set up Supabase (once, ~5 minutes)
1. Create a free project at https://supabase.com.
2. **SQL Editor > New query**: paste all of `supabase/schema.sql` and press **Run**.
   (It creates the tables, Row Level Security policies and three functions. Safe to run again.)
3. **Authentication > Providers > Email**: keep it on. While developing you can switch **Confirm email** off so new
   accounts can log in immediately. With it on, people must click the link in their email first.
4. **Project Settings > API**: copy the **Project URL** and the **anon / publishable** key.
   Never use the `service_role` / secret key in this app.

## 2. Run it on your computer (Windows, Command Prompt)
```
cd budgetbuddy_streamlit
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
copy .streamlit\secrets.toml.example .streamlit\secrets.toml
```
Open `.streamlit\secrets.toml` and paste your URL and key. Then:
```
streamlit run app.py
```

**Try it without Supabase** (data lives in memory and vanishes when you stop it):
`set BUDGETBUDDY_DEMO=1` then `streamlit run app.py`

## 3. Put it online (Streamlit Community Cloud)
Push the folder to GitHub (the `.gitignore` already keeps `secrets.toml` out), create the app at
https://share.streamlit.io, and paste the same two lines of secrets under **Advanced settings > Secrets**:
```
[supabase]
url = "https://YOUR-PROJECT.supabase.co"
anon_key = "YOUR-ANON-OR-PUBLISHABLE-KEY"
```
In Supabase **Authentication > URL Configuration**, set the Site URL to your app's address.

## How it fits together
| Layer | File | Job |
|---|---|---|
| Rules | `logic.py` | Budget maths and suggestions. No Streamlit, no database. |
| Service | `service.py` | Validation and every action a user can take. |
| Data | `repository.py` | The only code that talks to Supabase (`MemoryRepository` is the demo/test twin). |
| Accounts | `auth.py` | Supabase Auth: sign up, log in, log out, change password. |
| Pages | `views/*.py`, `ui.py`, `assets/style.css` | Streamlit pages styled to match Figma. |
| Entry | `app.py` | Routing: log in > welcome (pick a profile) > the five pages. |

## Security notes
- Every database request runs **as the logged-in user**. Row Level Security (see `schema.sql`) limits each user to
  their own rows, so the protection lives in the database, not just in the app.
- Each browser session gets its own Supabase client; nothing is shared between visitors.
- Only the anon key is used. Passwords are handled by Supabase Auth and never stored by this app.
- Anything shown as HTML is escaped first.

## Known limits
- **Refreshing the browser tab logs you out.** Streamlit keeps the login in the server-side session, not a cookie.
- There is no "forgot password" screen yet (Supabase can send reset emails; it just isn't wired in).
- The suggestions need two closed periods before they use your own history.

## Tests
```
python -m unittest discover -s tests -v
```
`test_repositories.py` also runs against a real Postgres + PostgREST when the `BB_*` variables are set (see the file header).
