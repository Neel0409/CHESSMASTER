# CHESSMASTER – Ultimate Chess Arena

**CHESSMASTER** is a full-stack, real-time chess gaming platform built with **Django**, **Django REST Framework**, **Django Channels (WebSockets + Daphne ASGI)**, **python-chess**, **Stockfish** (with a built-in alpha-beta minimax fallback engine), and **Bootstrap 5**.

> **IMPORTANT SECURITY WARNING:**  
> Development credentials (`admin` / `admin1234`) and the local `.env` `DJANGO_SECRET_KEY` are strictly for local development. **Change the admin password, rotate `DJANGO_SECRET_KEY`, and set `DJANGO_DEBUG=False` before deploying to production.**

---

## Features

- **Offline Pass & Play (Same Device):** Full FIDE rules validated on the backend via `python-chess` (castling, en passant, pawn promotion modal, threefold repetition, 50-move rule, insufficient material, stalemate, checkmate, undo, resign, draw offers, board flipping, captured pieces, move history).
- **Play Against Computer (AI):** Supports Easy, Medium, and Hard difficulty levels and playing as White, Black, or Random. Uses **Stockfish** when configured, or automatically falls back to an alpha-beta minimax chess engine with piece-square tables.
- **Online Multiplayer (Real-Time WebSockets):** Private room codes, shareable invite links, public challenge lobby, quick random matchmaking, optional spectator mode, live match timers, reconnection handling, live chat, resign, and draw agreements.
- **User Accounts & Statistics:** Registration, login/logout, profile picture upload (validated size/extension/image integrity), password change, password reset flow, personal dashboard, win/loss/draw stats, streaks, and ELO rating history.
- **Global Leaderboard:** ELO ratings updated from completed rated online matches, search, sorting by rating/wins/win-rate/games, and pagination.
- **Responsive Dark/Light UI:** Dark navy/gold/emerald gaming theme with dark/light toggle, mobile navigation, toast notifications, and confirmation modals.

---

## Project Structure

```text
Chess/
├── manage.py
├── requirements.txt
├── .env.example
├── .gitignore
├── README.md
├── config/
│   ├── settings.py
│   ├── urls.py
│   ├── asgi.py
│   └── wsgi.py
├── accounts/        # Registration, login, profiles, stats, ELO history
├── chess_game/      # ChessGame, ChessMove, python-chess rules, Stockfish + fallback AI
├── multiplayer/     # ChessRoom, GameInvitation, WebSocket consumer & routing
├── leaderboard/     # Global rankings, search, sorting, pagination
├── dashboard/       # Landing page and player dashboard
├── templates/       # Bootstrap 5 + custom Django templates
├── static/          # CSS & modular JS (interactive SVG ChessBoard widget)
└── media/           # Uploaded user avatars
```

---

## Quick Start (Windows PowerShell)

If you are setting up from scratch or cloning the project:

```powershell
# 1. Create and activate the virtual environment
python -m venv venv
.\venv\Scripts\Activate.ps1

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure environment variables (edit .env as needed)
Copy-Item .env.example .env -ErrorAction SilentlyContinue

# 4. Run database migrations
python manage.py migrate

# 5. Collect static files (optional for dev, required for production)
python manage.py collectstatic --noinput

# 6. Start the ASGI development server (supports HTTP + WebSockets)
python manage.py runserver
```

Open your browser to: **http://127.0.0.1:8000/**

### Development Superuser
A development superuser was seeded during setup (if not already present):
- **Username:** `admin`
- **Password:** `admin1234`
- **Admin Panel:** http://127.0.0.1:8000/admin/

*(Change this password immediately before any public or production deployment.)*

---

## Installing & Configuring Stockfish (Optional)

CHESSMASTER uses **Stockfish** via UCI (`python-chess`) when available, and gracefully falls back to its built-in alpha-beta minimax engine if Stockfish is not installed.

1. **Windows:** Download the Stockfish Windows binary from https://stockfishchess.org/download/ and extract it (e.g., `C:\tools\stockfish\stockfish-windows-x86-64-avx2.exe`).
2. **Linux (Ubuntu/Debian):** `sudo apt update && sudo apt install stockfish`
3. **macOS (Homebrew):** `brew install stockfish`
4. Set `STOCKFISH_PATH` in your `.env` file:
   ```env
   STOCKFISH_PATH=C:\tools\stockfish\stockfish-windows-x86-64-avx2.exe
   ```
5. Restart the Django server. Visit `/computer/` to verify Stockfish is detected.

---

## Testing Online Multiplayer Locally

Because WebSockets use session cookies:
1. Start the server (`python manage.py runserver`).
2. Open a normal browser window and log in as **Player A** (or register a new account).
3. Open a **Private/Incognito** browser window (or a second browser) and log in as **Player B**.
4. In Window A, go to **Online Multiplayer** (`/online/`), create a room, and copy the **Room Code** or **Invite Link**.
5. In Window B, enter the Room Code (or open the Invite Link) to join the match.
6. Play moves in real time—both boards, clocks, connection indicators, and ELO ratings synchronize live via WebSockets.

---

## Running Automated Tests

```powershell
.\venv\Scripts\python.exe manage.py test --verbosity=2
```

Tests cover:
- User registration, login/logout, duplicate email/username prevention, login-required routes
- Local/AI/Online game creation, legal moves, illegal move rejection, out-of-turn move rejection
- Checkmate detection (Fool's Mate), draw detection (agreement & threefold repetition), pawn promotion, undo
- Room creation, joining, private room authorization (`403` REST / WebSocket close), leaving waiting rooms
- End-to-end WebSocket multiplayer gameplay and ELO rating / statistics updates
- Leaderboard sorting, searching, and ranking APIs

---

## REST API Documentation

All endpoints return JSON and use session authentication (`X-CSRFToken` required for mutating requests from browsers).

### Authentication & Profile
| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| `POST` | `/api/auth/register/` | Public | Register account (`username`, `email`, `password`, `confirm_password`) |
| `POST` | `/api/auth/login/` | Public | Log in (`username`, `password`) |
| `POST` | `/api/auth/logout/` | Authenticated | Log out current session |
| `GET` | `/api/auth/me/` | Authenticated | Get current user profile & stats |
| `GET` / `PATCH` | `/api/profile/` | Authenticated | View or update own profile (`bio`, `country`, `avatar`) |
| `GET` | `/api/profile/<username>/` | Public | View public profile of a player |
| `GET` | `/api/profile/stats/` | Authenticated | View own statistics & rating history |
| `GET` | `/api/profile/<username>/stats/` | Public | View player statistics & rating history |

### Chess Games & AI
| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| `GET` | `/api/engine/status/` | Public | Check Stockfish / fallback engine status |
| `GET` / `POST` | `/api/games/` | Session/User | List recent games or create a `local` / `ai` game |
| `GET` | `/api/games/<game_id>/` | Participant | Get full game state, FEN, legal moves, clocks, captured pieces |
| `POST` | `/api/games/<game_id>/move/` | Participant | Submit move (`uci` or `from_square`, `to_square`, `promotion`) |
| `POST` | `/api/games/<game_id>/ai-move/` | Participant | Trigger AI response move on an AI game |
| `GET` | `/api/games/<game_id>/moves/` | Public/Participant | Get move history and PGN |
| `POST` | `/api/games/<game_id>/undo/` | Participant | Undo last move (`local` / `ai` only) |
| `POST` | `/api/games/<game_id>/resign/` | Participant | Resign active game |
| `POST` | `/api/games/<game_id>/offer-draw/` | Participant | Offer draw (`local` / `online`) |
| `POST` | `/api/games/<game_id>/accept-draw/` | Participant | Accept or decline draw (`{"accept": true}`) |

### Online Multiplayer Rooms & WebSockets
| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| `GET` / `POST` | `/api/online/rooms/` | Authenticated | List public/my rooms or create a new room |
| `POST` | `/api/online/rooms/join/` | Authenticated | Join a waiting room by `room_code` |
| `GET` | `/api/online/rooms/<room_code>/` | Member / Spectator | Get room & game state |
| `POST` | `/api/online/rooms/<room_code>/leave/` | Member | Leave waiting room or forfeit active match |
| `POST` | `/api/online/matchmaking/` | Authenticated | Join open public room or create one |
| `WS` | `/ws/room/<room_code>/` | Authenticated Member | Real-time WebSocket (`make_move`, `resign`, `offer_draw`, `respond_draw`, `chat`, `sync`) |

### Leaderboard
| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| `GET` | `/api/leaderboard/` | Public | Paginated leaderboard (`?q=`, `?sort=rating\|wins\|win_rate\|games`, `?page=`) |
| `GET` | `/api/leaderboard/rank/<username>/` | Public | Global rank and stats for a specific player |

---

## Production Deployment Guide (Render)

### Included Deployment Files
- `render.yaml` — Render Blueprint provisioning:
  - `chessmaster-web` (`daphne -b 0.0.0.0 -p $PORT config.asgi:application`, health check `/healthz/`)
  - `chessmaster-db` (Managed PostgreSQL via `DATABASE_URL`)
  - `chessmaster-redis` (Managed Render Key Value / Redis via `REDIS_URL`)
- `build.sh` — Installs dependencies, collects static files via WhiteNoise, and runs `migrate --noinput`
- `Procfile` — ASGI process command (`daphne -b 0.0.0.0 -p $PORT config.asgi:application`)

### Required Production Environment Variables
1. Set these on your Render service (auto-wired when using `render.yaml`):
   ```env
   DJANGO_DEBUG=False
   DJANGO_SECRET_KEY=<generate-a-64-char-cryptographic-random-secret>
   DJANGO_ALLOWED_HOSTS=your-app.onrender.com
   DJANGO_CSRF_TRUSTED_ORIGINS=https://your-app.onrender.com
   DATABASE_URL=postgres://user:password@db-host:5432/chessmaster?sslmode=require
   DB_SSL_REQUIRE=True
   REDIS_URL=redis://redis-host:6379
   ```
2. **Persistent Media Uploads (Avatars):** Render's container filesystem is ephemeral. For persistent user profile picture uploads in production, either:
   - Configure S3-compatible object storage (`AWS_STORAGE_BUCKET_NAME`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, and optionally `AWS_S3_ENDPOINT_URL` for Cloudflare R2 / Spaces), **or**
   - Attach a Render Persistent Disk and set `MEDIA_ROOT_DIR=/var/data/media`.
3. **Production Checks Before Deploying:**
   ```powershell
   python manage.py check
   python manage.py makemigrations --check --dry-run
   python manage.py migrate --check
   python manage.py test
   ```
4. **Create Production Superuser (after first deploy in Render Shell):**
   ```bash
   python manage.py createsuperuser
   ```

