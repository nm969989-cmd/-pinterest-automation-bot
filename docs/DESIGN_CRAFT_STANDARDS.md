# Design & Motion Craft Standards (Anti-AI-Slop Spec)

Applies to all **Figma** (`7znkwxGHS7vjkpiZtnYtjE`), **Stitch** (`16899160602287416306`), and live **site/** CSS/JS updates.

## Core Principles
1. **Hairline Surface Depth Over Neon Glows**
   - Separate layers with `1px` translucent borders (`rgba(255,255,255,0.08–0.14)`) and subtle top-edge inner highlights (`inset 0 1px 0 rgba(255,255,255,0.06)`).
   - Never add loud multi-stop rainbow gradients, oversized blur blobs, or pulsing CTA rings.
2. **Weighted Editorial Motion (GPU-Only)**
   - Primary easing: `--ease-editorial: cubic-bezier(0.22, 1, 0.36, 1)` (`180ms–240ms`).
   - Tactile press: `transform: scale(0.985)` (`90ms`).
   - Card hover (fine pointers only): `translateY(-2px)` + subtle hairline brighten.
   - Animate **only** `transform` and `opacity` — never `width`, `height`, `top`, or `left`.
3. **Typography & Stability**
   - Display: `Space Grotesk` · Body: `Inter`.
   - Always apply `font-variant-numeric: tabular-nums` to prices, counters, and metrics so digits never jump.
   - Body contrast floor ≥ `4.5:1` on Obsidian surfaces (`#09090b` / `#111114`).
4. **Accessibility & Respect**
   - Always honor `@media (prefers-reduced-motion: reduce)`.
   - Keep focus rings crisp (`2px solid #818cf8`, `offset: 2px`).
5. **Affiliate & Compliance Invariants**
   - Verbatim Amazon disclosure in footer; zero top `.disclosure-bar`.
   - Zero cookies, zero tracking ads, zero fabricated prices/ratings/revenue.
