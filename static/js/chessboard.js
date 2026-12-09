/**
 * CHESSMASTER Interactive SVG ChessBoard Component
 * Supports click-to-move, drag-and-drop, legal move highlighting,
 * last move highlight, check highlight, promotion modal, board flipping,
 * captured pieces, and move history rendering.
 */
(function (window) {
    "use strict";

    const PIECE_SVGS = {
        P: `<svg viewBox="0 0 45 45"><path d="M22.5 9c-2.21 0-4 1.79-4 4 0 .89.29 1.71.78 2.38C17.33 16.5 16 18.59 16 21c0 2.03.94 3.84 2.41 5.03-3 1.06-7.41 5.55-7.41 13.47h23c0-7.92-4.41-12.41-7.41-13.47 1.47-1.19 2.41-3 2.41-5.03 0-2.41-1.33-4.5-3.28-5.62.49-.67.78-1.49.78-2.38 0-2.21-1.79-4-4-4z" fill="#fff" stroke="#111827" stroke-width="1.8" stroke-linecap="round"/></svg>`,
        N: `<svg viewBox="0 0 45 45"><g fill="#fff" stroke="#111827" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M22 10c10.5 1 16.5 8 16 29H15c0-9 10-6.5 8-21"/><path d="M24 18c.38 2.91-5.55 7.37-8 9-3 2-2.82 4.34-5 4-1.042-.94 1.41-3.04 0-3-1 0 .19 1.23-1 2-1 0-4.003 1-4-4 0-2 6-12 6-12s1.89-1.9 2-3.5c-.73-.994-.5-2-.5-3 1-1 3 2.5 3 2.5h2s.78-1.992 2.5-3c1 0 1 3 1 3"/><circle cx="15" cy="15.5" r="1" fill="#111827"/></g></svg>`,
        B: `<svg viewBox="0 0 45 45"><g fill="#fff" stroke="#111827" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M9 36c3.39-.97 10.11.43 13.5-2 3.39 2.43 10.11 1.03 13.5 2 0 0 1.65.54 3 2-.68.97-1.65.99-3 .5-3.39-.97-10.11.46-13.5-1-3.39 1.46-10.11.03-13.5 1-1.354.49-2.323.47-3-.5 1.354-1.94 3-2 3-2z"/><path d="M15 32c2.5 2.5 12.5 2.5 15 0 .5-1.5 0-2 0-2 0-2.5-2.5-4-2.5-4 5.5-1.5 6-11.5-5-15.5-11 4-10.5 14-5 15.5 0 0-2.5 1.5-2.5 4 0 0-.5.5 0 2z"/><circle cx="22.5" cy="8" r="2.5"/><path d="M17.5 26h10M15 30h15M22.5 15.5v5M20 18h5" fill="none"/></g></svg>`,
        R: `<svg viewBox="0 0 45 45"><g fill="#fff" stroke="#111827" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M9 39h27v-3H9v3zM12 36v-4h21v4H12zM11 14V9h4v2h5V9h5v2h5V9h4v5"/><path d="M34 14l-3 3H14l-3-3"/><path d="M31 17v12.5H14V17"/><path d="M31 29.5l1.5 2.5h-20l1.5-2.5"/><path d="M11 14h23" fill="none"/></g></svg>`,
        Q: `<svg viewBox="0 0 45 45"><g fill="#fff" stroke="#111827" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="6" cy="12" r="2.5"/><circle cx="14" cy="9" r="2.5"/><circle cx="22.5" cy="8" r="2.5"/><circle cx="31" cy="9" r="2.5"/><circle cx="39" cy="12" r="2.5"/><path d="M9 26c8.5-1.5 21-1.5 27 0l2-12-7 11V11l-5.5 13.5-3-15-3 15-5.5-13.5V25L7 14l2 12z"/><path d="M9 26c0 2 1.5 2 2.5 4 1 1.5 1 1 .5 3.5-1.5 1-1.5 2.5-1.5 2.5-1.5 1.5.5 2.5.5 2.5 6.5 1 16.5 1 23 0 0 0 1.5-1 0-2.5 0 0 .5-1.5-1-2.5-.5-2.5-.5-2 .5-3.5 1-2 2.5-2 2.5-4-8.5-1.5-18.5-1.5-27 0z"/></g></svg>`,
        K: `<svg viewBox="0 0 45 45"><g fill="#fff" stroke="#111827" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M22.5 11.63V6M20 8h5" fill="none"/><path d="M22.5 25s4.5-7.5 3-10.5c0 0-1-2.5-3-2.5s-3 2.5-3 2.5c-1.5 3 3 10.5 3 10.5"/><path d="M11.5 37c5.5 3.5 15.5 3.5 21 0v-7s9-4.5 6-10.5c-4-6.5-13.5-3.5-16 4V27v-3.5c-3.5-7.5-13-10.5-16-4-3 6 5 10 5 10V37z"/><path d="M11.5 30c5.5-3 15.5-3 21 0M11.5 33.5c5.5-3 15.5-3 21 0M11.5 37c5.5-3 15.5-3 21 0" fill="none"/></g></svg>`,
        p: `<svg viewBox="0 0 45 45"><path d="M22.5 9c-2.21 0-4 1.79-4 4 0 .89.29 1.71.78 2.38C17.33 16.5 16 18.59 16 21c0 2.03.94 3.84 2.41 5.03-3 1.06-7.41 5.55-7.41 13.47h23c0-7.92-4.41-12.41-7.41-13.47 1.47-1.19 2.41-3 2.41-5.03 0-2.41-1.33-4.5-3.28-5.62.49-.67.78-1.49.78-2.38 0-2.21-1.79-4-4-4z" fill="#18181b" stroke="#f8fafc" stroke-width="1.3" stroke-linecap="round"/></svg>`,
        n: `<svg viewBox="0 0 45 45"><g fill="#18181b" stroke="#f8fafc" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"><path d="M22 10c10.5 1 16.5 8 16 29H15c0-9 10-6.5 8-21"/><path d="M24 18c.38 2.91-5.55 7.37-8 9-3 2-2.82 4.34-5 4-1.042-.94 1.41-3.04 0-3-1 0 .19 1.23-1 2-1 0-4.003 1-4-4 0-2 6-12 6-12s1.89-1.9 2-3.5c-.73-.994-.5-2-.5-3 1-1 3 2.5 3 2.5h2s.78-1.992 2.5-3c1 0 1 3 1 3"/><circle cx="15" cy="15.5" r="1" fill="#f8fafc"/></g></svg>`,
        b: `<svg viewBox="0 0 45 45"><g fill="#18181b" stroke="#f8fafc" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"><path d="M9 36c3.39-.97 10.11.43 13.5-2 3.39 2.43 10.11 1.03 13.5 2 0 0 1.65.54 3 2-.68.97-1.65.99-3 .5-3.39-.97-10.11.46-13.5-1-3.39 1.46-10.11.03-13.5 1-1.354.49-2.323.47-3-.5 1.354-1.94 3-2 3-2z"/><path d="M15 32c2.5 2.5 12.5 2.5 15 0 .5-1.5 0-2 0-2 0-2.5-2.5-4-2.5-4 5.5-1.5 6-11.5-5-15.5-11 4-10.5 14-5 15.5 0 0-2.5 1.5-2.5 4 0 0-.5.5 0 2z"/><circle cx="22.5" cy="8" r="2.5"/><path d="M17.5 26h10M15 30h15M22.5 15.5v5M20 18h5" fill="none"/></g></svg>`,
        r: `<svg viewBox="0 0 45 45"><g fill="#18181b" stroke="#f8fafc" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"><path d="M9 39h27v-3H9v3zM12 36v-4h21v4H12zM11 14V9h4v2h5V9h5v2h5V9h4v5"/><path d="M34 14l-3 3H14l-3-3"/><path d="M31 17v12.5H14V17"/><path d="M31 29.5l1.5 2.5h-20l1.5-2.5"/><path d="M11 14h23" fill="none"/></g></svg>`,
        q: `<svg viewBox="0 0 45 45"><g fill="#18181b" stroke="#f8fafc" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"><circle cx="6" cy="12" r="2.5"/><circle cx="14" cy="9" r="2.5"/><circle cx="22.5" cy="8" r="2.5"/><circle cx="31" cy="9" r="2.5"/><circle cx="39" cy="12" r="2.5"/><path d="M9 26c8.5-1.5 21-1.5 27 0l2-12-7 11V11l-5.5 13.5-3-15-3 15-5.5-13.5V25L7 14l2 12z"/><path d="M9 26c0 2 1.5 2 2.5 4 1 1.5 1 1 .5 3.5-1.5 1-1.5 2.5-1.5 2.5-1.5 1.5.5 2.5.5 2.5 6.5 1 16.5 1 23 0 0 0 1.5-1 0-2.5 0 0 .5-1.5-1-2.5-.5-2.5-.5-2 .5-3.5 1-2 2.5-2 2.5-4-8.5-1.5-18.5-1.5-27 0z"/></g></svg>`,
        k: `<svg viewBox="0 0 45 45"><g fill="#18181b" stroke="#f8fafc" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"><path d="M22.5 11.63V6M20 8h5" fill="none"/><path d="M22.5 25s4.5-7.5 3-10.5c0 0-1-2.5-3-2.5s-3 2.5-3 2.5c-1.5 3 3 10.5 3 10.5"/><path d="M11.5 37c5.5 3.5 15.5 3.5 21 0v-7s9-4.5 6-10.5c-4-6.5-13.5-3.5-16 4V27v-3.5c-3.5-7.5-13-10.5-16-4-3 6 5 10 5 10V37z"/><path d="M11.5 30c5.5-3 15.5-3 21 0M11.5 33.5c5.5-3 15.5-3 21 0M11.5 37c5.5-3 15.5-3 21 0" fill="none"/></g></svg>`,
    };

    const FILES = ["a", "b", "c", "d", "e", "f", "g", "h"];
    const RANKS = ["8", "7", "6", "5", "4", "3", "2", "1"];

    function parseFenBoard(fen) {
        const placement = (fen || "").split(" ")[0];
        const rows = placement.split("/");
        const map = {};
        for (let r = 0; r < 8; r++) {
            let fileIdx = 0;
            const rowStr = rows[r] || "";
            for (let i = 0; i < rowStr.length; i++) {
                const ch = rowStr[i];
                if (ch >= "1" && ch <= "8") {
                    fileIdx += parseInt(ch, 10);
                } else {
                    const sq = FILES[fileIdx] + RANKS[r];
                    map[sq] = ch;
                    fileIdx++;
                }
            }
        }
        return map;
    }

    function isWhitePiece(pieceChar) {
        return pieceChar && pieceChar === pieceChar.toUpperCase();
    }

    class ChessBoardWidget {
        constructor(containerEl, options = {}) {
            this.container = containerEl;
            this.orientation = options.orientation || "white";
            this.playableColor = options.playableColor || "both"; // 'white', 'black', 'both', 'none'
            this.onMove = options.onMove || (() => {});
            this.state = null;
            this.selectedSquare = null;
            this.dragSource = null;
            this.pendingPromotion = null;
            this._buildPromotionModal();
        }

        _buildPromotionModal() {
            this.promoModalEl = document.getElementById("cmPromotionModal");
            if (this.promoModalEl) {
                this.promoModal = bootstrap.Modal.getOrCreateInstance(this.promoModalEl);
            }
        }

        setPlayableColor(color) {
            this.playableColor = color;
        }

        setOrientation(orientation) {
            this.orientation = orientation === "black" ? "black" : "white";
            if (this.state) this.render(this.state);
        }

        flip() {
            this.orientation = this.orientation === "white" ? "black" : "white";
            if (this.state) this.render(this.state);
        }

        canInteractWithPiece(pieceChar) {
            if (!this.state || this.state.status !== "active") return false;
            const pieceColor = isWhitePiece(pieceChar) ? "white" : "black";
            if (pieceColor !== this.state.turn) return false;
            if (this.playableColor === "none") return false;
            if (this.playableColor === "both") return true;
            return pieceColor === this.playableColor;
        }

        render(gameState) {
            this.state = gameState;
            if (
                this.selectedSquare &&
                (!gameState.legal_moves || !gameState.legal_moves[this.selectedSquare])
            ) {
                this.selectedSquare = null;
            }
            this._drawBoard();
        }

        _drawBoard() {
            const state = this.state;
            if (!state) return;
            const boardMap = parseFenBoard(state.fen);
            const legalTargets = this.selectedSquare
                ? (state.legal_moves && state.legal_moves[this.selectedSquare]) || []
                : [];
            const legalToSet = new Set(legalTargets.map((m) => m.to));

            const rankOrder = this.orientation === "white" ? [0, 1, 2, 3, 4, 5, 6, 7] : [7, 6, 5, 4, 3, 2, 1, 0];
            const fileOrder = this.orientation === "white" ? [0, 1, 2, 3, 4, 5, 6, 7] : [7, 6, 5, 4, 3, 2, 1, 0];

            this.container.innerHTML = "";
            this.container.className = "cm-chessboard";

            for (let rPos = 0; rPos < 8; rPos++) {
                const r = rankOrder[rPos];
                for (let fPos = 0; fPos < 8; fPos++) {
                    const f = fileOrder[fPos];
                    const sqName = FILES[f] + RANKS[r];
                    const isLight = (r + f) % 2 === 0;
                    const sqEl = document.createElement("div");
                    sqEl.className = `cm-square ${isLight ? "light" : "dark"}`;
                    sqEl.dataset.square = sqName;

                    if (
                        state.last_move &&
                        (state.last_move.from_square === sqName || state.last_move.to_square === sqName)
                    ) {
                        sqEl.classList.add("last-move");
                    }
                    if (this.selectedSquare === sqName) {
                        sqEl.classList.add("selected");
                    }
                    if (state.check_square === sqName) {
                        sqEl.classList.add("in-check");
                    }

                    // Rank / file coordinates on outer edges
                    if (fPos === 0) {
                        const rankLbl = document.createElement("span");
                        rankLbl.className = "cm-coord-rank";
                        rankLbl.textContent = RANKS[r];
                        sqEl.appendChild(rankLbl);
                    }
                    if (rPos === 7) {
                        const fileLbl = document.createElement("span");
                        fileLbl.className = "cm-coord-file";
                        fileLbl.textContent = FILES[f];
                        sqEl.appendChild(fileLbl);
                    }

                    const piece = boardMap[sqName];

                    // Legal move indicator
                    if (legalToSet.has(sqName)) {
                        const indicator = document.createElement("div");
                        indicator.className = piece ? "cm-legal-ring" : "cm-legal-dot";
                        sqEl.appendChild(indicator);
                    }

                    if (piece) {
                        const pieceEl = document.createElement("div");
                        pieceEl.className = "cm-piece";
                        pieceEl.innerHTML = PIECE_SVGS[piece] || "";
                        const draggable = this.canInteractWithPiece(piece);
                        pieceEl.draggable = draggable;
                        if (!draggable) {
                            pieceEl.style.cursor = "pointer";
                        }

                        pieceEl.addEventListener("dragstart", (e) => {
                            if (!this.canInteractWithPiece(piece)) {
                                e.preventDefault();
                                return;
                            }
                            this.dragSource = sqName;
                            this.selectedSquare = sqName;
                            e.dataTransfer.setData("text/plain", sqName);
                            e.dataTransfer.effectAllowed = "move";
                            setTimeout(() => this._highlightDragTargets(sqName), 0);
                        });
                        pieceEl.addEventListener("dragend", () => {
                            this.dragSource = null;
                        });
                        sqEl.appendChild(pieceEl);
                    }

                    sqEl.addEventListener("click", () => this._handleSquareClick(sqName, piece));
                    sqEl.addEventListener("dragover", (e) => {
                        if (this.dragSource) {
                            e.preventDefault();
                            sqEl.classList.add("drag-over");
                        }
                    });
                    sqEl.addEventListener("dragleave", () => {
                        sqEl.classList.remove("drag-over");
                    });
                    sqEl.addEventListener("drop", (e) => {
                        e.preventDefault();
                        sqEl.classList.remove("drag-over");
                        const fromSq = this.dragSource || e.dataTransfer.getData("text/plain");
                        this.dragSource = null;
                        if (fromSq && fromSq !== sqName) {
                            this._attemptMove(fromSq, sqName);
                        }
                    });

                    this.container.appendChild(sqEl);
                }
            }
        }

        _highlightDragTargets(fromSq) {
            const targets = (this.state.legal_moves && this.state.legal_moves[fromSq]) || [];
            const toSet = new Set(targets.map((t) => t.to));
            this.container.querySelectorAll(".cm-square").forEach((el) => {
                el.classList.remove("selected");
                el.querySelectorAll(".cm-legal-dot, .cm-legal-ring").forEach((n) => n.remove());
                const sq = el.dataset.square;
                if (sq === fromSq) el.classList.add("selected");
                if (toSet.has(sq)) {
                    const hasPiece = !!el.querySelector(".cm-piece");
                    const ind = document.createElement("div");
                    ind.className = hasPiece ? "cm-legal-ring" : "cm-legal-dot";
                    el.appendChild(ind);
                }
            });
        }

        _handleSquareClick(sqName, piece) {
            if (!this.state || this.state.status !== "active") return;

            if (this.selectedSquare === sqName) {
                this.selectedSquare = null;
                this._drawBoard();
                return;
            }

            if (this.selectedSquare) {
                const legalMoves = (this.state.legal_moves && this.state.legal_moves[this.selectedSquare]) || [];
                const matching = legalMoves.filter((m) => m.to === sqName);
                if (matching.length > 0) {
                    this._attemptMove(this.selectedSquare, sqName);
                    return;
                }
            }

            if (piece && this.canInteractWithPiece(piece)) {
                this.selectedSquare = sqName;
                this._drawBoard();
            } else {
                this.selectedSquare = null;
                this._drawBoard();
            }
        }

        _attemptMove(fromSq, toSq) {
            const legalMoves = (this.state.legal_moves && this.state.legal_moves[fromSq]) || [];
            const matching = legalMoves.filter((m) => m.to === toSq);
            if (matching.length === 0) {
                this.selectedSquare = null;
                this._drawBoard();
                return;
            }

            // Check if promotion choices exist
            const promos = matching.filter((m) => m.promotion);
            if (promos.length > 0 && this.promoModalEl) {
                this._promptPromotion(fromSq, toSq, this.state.turn);
                return;
            }

            this.selectedSquare = null;
            this.onMove({ from_square: fromSq, to_square: toSq, promotion: "" });
        }

        _promptPromotion(fromSq, toSq, color) {
            const choicesEl = document.getElementById("cmPromotionChoices");
            if (!choicesEl) return;
            const pieces = color === "white" ? ["Q", "R", "B", "N"] : ["q", "r", "b", "n"];
            choicesEl.innerHTML = "";
            pieces.forEach((p) => {
                const btn = document.createElement("button");
                btn.type = "button";
                btn.className = "btn btn-cm-outline p-2 d-flex flex-column align-items-center";
                btn.style.width = "76px";
                btn.innerHTML = `<div style="width:48px;height:48px;">${PIECE_SVGS[p]}</div><small class="mt-1 fw-bold">${p.toUpperCase()}</small>`;
                btn.addEventListener("click", () => {
                    this.promoModal.hide();
                    this.selectedSquare = null;
                    this.onMove({
                        from_square: fromSq,
                        to_square: toSq,
                        promotion: p.toLowerCase(),
                    });
                });
                choicesEl.appendChild(btn);
            });
            this.promoModal.show();
        }
    }

    function renderCapturedPieces(containerEl, pieceCodes) {
        if (!containerEl) return;
        containerEl.innerHTML = "";
        (pieceCodes || []).forEach((code) => {
            const span = document.createElement("span");
            span.style.display = "inline-block";
            span.style.width = "20px";
            span.style.height = "20px";
            span.innerHTML = PIECE_SVGS[code] || "";
            containerEl.appendChild(span);
        });
    }

    function renderMovesList(containerEl, moves) {
        if (!containerEl) return;
        if (!moves || moves.length === 0) {
            containerEl.innerHTML = `<div class="text-center cm-muted py-4 small">No moves played yet. White to move.</div>`;
            return;
        }
        let html = "";
        for (let i = 0; i < moves.length; i += 2) {
            const w = moves[i];
            const b = moves[i + 1];
            html += `
                <div class="cm-move-row">
                    <span class="cm-muted">${w.move_number}.</span>
                    <span class="fw-semibold">${window.escapeHtml(w.san)}</span>
                    <span class="fw-semibold">${b ? window.escapeHtml(b.san) : ""}</span>
                </div>
            `;
        }
        containerEl.innerHTML = html;
        containerEl.scrollTop = containerEl.scrollHeight;
    }

    function formatClock(seconds) {
        const s = Math.max(0, Math.floor(seconds || 0));
        const mins = Math.floor(s / 60);
        const secs = s % 60;
        return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
    }

    window.ChessBoardWidget = ChessBoardWidget;
    window.renderCapturedPieces = renderCapturedPieces;
    window.renderMovesList = renderMovesList;
    window.formatChessClock = formatClock;
})(window);
