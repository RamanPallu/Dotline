/*
 * DotLine Native C11 Bit-Packed & Tiled Jacquard CAD Core Engine (dl_core)
 * Compiled via clang -O3 -shared for zero-overhead thinning, strict 1/2/3-px
 * symmetric patterns, 1-bit raw packing, and warp-column hook optimization.
 */

#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#define DL_EXPORT __declspec(dllexport)
#else
#define DL_EXPORT __attribute__((visibility("default")))
#endif

DL_EXPORT int dl_version(void) {
    return 1;
}

static int n8_ring_components(const uint8_t *w, int stride) {
    /* 8-ring clockwise around center (1,1) in 3x3 window */
    static const int dy[8] = {-1, -1, 0, 1, 1, 1, 0, -1};
    static const int dx[8] = {0, 1, 1, 1, 0, -1, -1, -1};
    uint8_t active[8];
    int n_act = 0;
    for (int i = 0; i < 8; i++) {
        active[i] = w[dy[i] * stride + dx[i]] ? 1 : 0;
        if (active[i]) n_act++;
    }
    if (n_act == 0) return 0;

    uint8_t vis[8] = {0};
    int stack[8];
    int comps = 0;
    for (int start = 0; start < 8; start++) {
        if (!active[start] || vis[start]) continue;
        comps++;
        int sp = 0;
        stack[sp++] = start;
        vis[start] = 1;
        while (sp > 0) {
            int cur = stack[--sp];
            int cy = dy[cur], cx = dx[cur];
            for (int nxt = 0; nxt < 8; nxt++) {
                if (!active[nxt] || vis[nxt]) continue;
                int ddy = dy[nxt] - cy;
                int ddx = dx[nxt] - cx;
                if (ddy >= -1 && ddy <= 1 && ddx >= -1 && ddx <= 1) {
                    vis[nxt] = 1;
                    stack[sp++] = nxt;
                }
            }
        }
    }
    return comps;
}

static int n4_count_win(const uint8_t *c, int stride) {
    return (c[-stride] ? 1 : 0) + (c[stride] ? 1 : 0) + (c[-1] ? 1 : 0) + (c[1] ? 1 : 0);
}

DL_EXPORT int dl_zhang_suen_thin(const uint8_t *src, uint8_t *dst, int w, int h, int max_iters) {
    if (!src || !dst || w <= 0 || h <= 0) return -1;
    memset(dst, 0, (size_t)w * (size_t)h);

    /* Tight crop bounding box around active foreground pixels */
    int min_x = w, max_x = -1, min_y = h, max_y = -1;
    for (int y = 0; y < h; y++) {
        const uint8_t *row = src + (size_t)y * (size_t)w;
        for (int x = 0; x < w; x++) {
            if (row[x]) {
                if (x < min_x) min_x = x;
                if (x > max_x) max_x = x;
                if (y < min_y) min_y = y;
                if (y > max_y) max_y = y;
            }
        }
    }
    if (max_x < min_x || max_y < min_y) return 0;

    int bw = (max_x - min_x + 1);
    int bh = (max_y - min_y + 1);
    int pw = bw + 2;
    int ph = bh + 2;
    size_t p_sz = (size_t)pw * (size_t)ph;
    uint8_t *work = (uint8_t *)calloc(p_sz, 1);
    uint8_t *mark = (uint8_t *)calloc(p_sz, 1);
    if (!work || !mark) {
        free(work);
        free(mark);
        return -2;
    }

    for (int y = 0; y < bh; y++) {
        const uint8_t *srow = src + (size_t)(min_y + y) * (size_t)w + min_x;
        uint8_t *drow = work + (size_t)(y + 1) * (size_t)pw + 1;
        for (int x = 0; x < bw; x++) drow[x] = srow[x] ? 1 : 0;
    }

    if (max_iters <= 0) max_iters = 120;
    for (int iter = 0; iter < max_iters; iter++) {
        int any_changed = 0;
        for (int step = 0; step < 2; step++) {
            memset(mark, 0, p_sz);
            int step_changed = 0;
            for (int y = 1; y <= bh; y++) {
                uint8_t *cur = work + (size_t)y * (size_t)pw;
                uint8_t *up = cur - pw;
                uint8_t *dn = cur + pw;
                uint8_t *mrow = mark + (size_t)y * (size_t)pw;
                for (int x = 1; x <= bw; x++) {
                    if (!cur[x]) continue;
                    uint8_t p2 = up[x], p3 = up[x + 1], p4 = cur[x + 1], p5 = dn[x + 1];
                    uint8_t p6 = dn[x], p7 = dn[x - 1], p8 = cur[x - 1], p9 = up[x - 1];
                    int b = p2 + p3 + p4 + p5 + p6 + p7 + p8 + p9;
                    if (b < 2 || b > 6) continue;
                    int a = ((p2 == 0) & p3) + ((p3 == 0) & p4) + ((p4 == 0) & p5) + ((p5 == 0) & p6)
                          + ((p6 == 0) & p7) + ((p7 == 0) & p8) + ((p8 == 0) & p9) + ((p9 == 0) & p2);
                    if (a != 1) continue;
                    if (step == 0) {
                        if ((p2 * p4 * p6) != 0 || (p4 * p6 * p8) != 0) continue;
                    } else {
                        if ((p2 * p4 * p8) != 0 || (p2 * p6 * p8) != 0) continue;
                    }
                    mrow[x] = 1;
                    step_changed = 1;
                }
            }
            if (step_changed) {
                any_changed = 1;
                for (size_t i = 0; i < p_sz; i++) {
                    if (mark[i]) work[i] = 0;
                }
            }
        }
        if (!any_changed) break;
    }

    for (int y = 0; y < bh; y++) {
        const uint8_t *srow = work + (size_t)(y + 1) * (size_t)pw + 1;
        uint8_t *drow = dst + (size_t)(min_y + y) * (size_t)w + min_x;
        memcpy(drow, srow, (size_t)bw);
    }

    free(work);
    free(mark);
    return 0;
}

DL_EXPORT int dl_enforce_strict_1px(uint8_t *grid, int w, int h, int connectivity) {
    if (!grid || w <= 0 || h <= 0) return -1;
    int pw = w + 2;
    int ph = h + 2;
    size_t p_sz = (size_t)pw * (size_t)ph;
    uint8_t *work = (uint8_t *)calloc(p_sz, 1);
    if (!work) return -2;

    for (int y = 0; y < h; y++) {
        const uint8_t *s = grid + (size_t)y * (size_t)w;
        uint8_t *d = work + (size_t)(y + 1) * (size_t)pw + 1;
        for (int x = 0; x < w; x++) d[x] = s[x] ? 1 : 0;
    }

    /* Iteratively peel 8-simple redundant pixels inside 2x2 clumps of sum >= 3 */
    for (int pass = 0; pass < 8; pass++) {
        int changed = 0;
        for (int y = 1; y <= h; y++) {
            uint8_t *row = work + (size_t)y * (size_t)pw;
            uint8_t *up = row - pw;
            uint8_t *dn = row + pw;
            for (int x = 1; x <= w; x++) {
                if (!row[x]) continue;
                int b0 = up[x - 1] + up[x] + row[x - 1] + row[x];
                int b1 = up[x] + up[x + 1] + row[x] + row[x + 1];
                int b2 = row[x - 1] + row[x] + dn[x - 1] + dn[x];
                int b3 = row[x] + row[x + 1] + dn[x] + dn[x + 1];
                int max_b = b0;
                if (b1 > max_b) max_b = b1;
                if (b2 > max_b) max_b = b2;
                if (b3 > max_b) max_b = b3;
                if (max_b < 3) continue;

                int deg8 = up[x - 1] + up[x] + up[x + 1] + row[x - 1] + row[x + 1] + dn[x - 1] + dn[x] + dn[x + 1];
                if (deg8 < 2) continue;
                if (n4_count_win(row + x, pw) >= 3 && max_b < 4) continue;
                if (n8_ring_components(row + x, pw) == 1) {
                    row[x] = 0;
                    changed = 1;
                }
            }
        }
        if (!changed) break;
    }

    for (int y = 0; y < h; y++) {
        const uint8_t *s = work + (size_t)(y + 1) * (size_t)pw + 1;
        memcpy(grid + (size_t)y * (size_t)w, s, (size_t)w);
    }
    free(work);

    if (connectivity == 4 && w >= 2 && h >= 2) {
        for (int y = 0; y < h - 1; y++) {
            uint8_t *r0 = grid + (size_t)y * (size_t)w;
            uint8_t *r1 = r0 + w;
            for (int x = 0; x < w - 1; x++) {
                if (r0[x] && r1[x + 1] && !r0[x + 1] && !r1[x]) {
                    r0[x + 1] = 1;
                }
                if (r0[x + 1] && r1[x] && !r0[x] && !r1[x + 1]) {
                    r0[x] = 1;
                }
            }
        }
    }
    return 0;
}

DL_EXPORT int dl_symmetric_thick_n(const uint8_t *skel, uint8_t *out, int w, int h, int line_width) {
    if (!skel || !out || w <= 0 || h <= 0) return -1;
    if (line_width <= 1) {
        size_t n = (size_t)w * (size_t)h;
        for (size_t i = 0; i < n; i++) out[i] = skel[i] ? 1 : 0;
        return 0;
    }

    memset(out, 0, (size_t)w * (size_t)h);

    if (line_width == 2) {
        /* Local-tangent normal-offset 2-px pattern: H -> +down, V/diag -> +right */
        for (int y = 0; y < h; y++) {
            const uint8_t *row = skel + (size_t)y * (size_t)w;
            const uint8_t *up = (y > 0) ? (row - w) : NULL;
            const uint8_t *dn = (y + 1 < h) ? (row + w) : NULL;
            for (int x = 0; x < w; x++) {
                if (!row[x]) continue;
                out[(size_t)y * (size_t)w + x] = 1;
                int horiz = ((x > 0 && row[x - 1]) || (x + 1 < w && row[x + 1])) ? 1 : 0;
                int vert = ((up && up[x]) || (dn && dn[x])) ? 1 : 0;
                if (horiz && !vert) {
                    if (y + 1 < h) out[(size_t)(y + 1) * (size_t)w + x] = 1;
                    else if (y > 0) out[(size_t)(y - 1) * (size_t)w + x] = 1;
                } else {
                    if (x + 1 < w) out[(size_t)y * (size_t)w + (x + 1)] = 1;
                    else if (x > 0) out[(size_t)y * (size_t)w + (x - 1)] = 1;
                }
            }
        }
        return 0;
    }

    /* line_width >= 3: Symmetric Manhattan cross stamp (exact 3px H/V & smooth 3px diagonals) */
    for (int y = 0; y < h; y++) {
        const uint8_t *row = skel + (size_t)y * (size_t)w;
        for (int x = 0; x < w; x++) {
            if (!row[x]) continue;
            size_t base = (size_t)y * (size_t)w + x;
            out[base] = 1;
            if (x > 0) out[base - 1] = 1;
            if (x + 1 < w) out[base + 1] = 1;
            if (y > 0) out[base - (size_t)w] = 1;
            if (y + 1 < h) out[base + (size_t)w] = 1;
        }
    }
    return 0;
}

static int columns_equal(const uint8_t *grid, int w, int h, int col_a, int col_b) {
    for (int y = 0; y < h; y++) {
        size_t off = (size_t)y * (size_t)w;
        if ((grid[off + col_a] > 0) != (grid[off + col_b] > 0)) return 0;
    }
    return 1;
}

DL_EXPORT int dl_analyze_hooks(
    const uint8_t *grid,
    int w,
    int h,
    int32_t *out_col_hook_map,
    uint8_t *out_col_flags,
    double *out_stats
) {
    /*
     * Cache-friendly row-major warp-column hasher & float analyzer.
     * Flags: bit 0 (1) = dead column, bit 1 (2) = mirror match with (w-1-x), bit 2 (4) = duplicate of earlier column.
     * out_stats[0..9]:
     *   0: total_ends (w)
     *   1: active_columns
     *   2: dead_columns
     *   3: unique_lift_columns
     *   4: duplicate_savings
     *   5: mirror_pairs
     *   6: symmetry_ratio (0..1)
     *   7: max_warp_float
     *   8: max_weft_float
     *   9: mirror_fold_hooks_needed
     */
    if (!grid || w <= 0 || h <= 0 || !out_stats) return -1;

    uint64_t *hashes = (uint64_t *)malloc((size_t)w * sizeof(uint64_t));
    int32_t *pop = (int32_t *)calloc((size_t)w, sizeof(int32_t));
    int32_t *cur_warp = (int32_t *)calloc((size_t)w, sizeof(int32_t));
    int32_t *max_warp = (int32_t *)calloc((size_t)w, sizeof(int32_t));
    if (!hashes || !pop || !cur_warp || !max_warp) {
        free(hashes); free(pop); free(cur_warp); free(max_warp);
        return -2;
    }

    for (int x = 0; x < w; x++) hashes[x] = 14695981039346656037ULL;

    int max_weft_float = 0;
    for (int y = 0; y < h; y++) {
        const uint8_t *row = grid + (size_t)y * (size_t)w;
        int cur_weft = 0;
        for (int x = 0; x < w; x++) {
            uint8_t v = row[x] ? 1 : 0;
            hashes[x] = (hashes[x] ^ (uint64_t)v) * 1099511628211ULL;
            if (v) {
                pop[x]++;
                cur_warp[x]++;
                if (cur_warp[x] > max_warp[x]) max_warp[x] = cur_warp[x];
                cur_weft++;
                if (cur_weft > max_weft_float) max_weft_float = cur_weft;
            } else {
                cur_warp[x] = 0;
                cur_weft = 0;
            }
        }
    }

    int max_warp_float = 0;
    int dead_cols = 0;
    int active_cols = 0;
    for (int x = 0; x < w; x++) {
        if (max_warp[x] > max_warp_float) max_warp_float = max_warp[x];
        if (pop[x] == 0) dead_cols++;
        else active_cols++;
    }

    /* Check mirror symmetry */
    int mirror_pairs = 0;
    int half = w / 2;
    for (int x = 0; x < half; x++) {
        int rx = w - 1 - x;
        if (hashes[x] == hashes[rx] && columns_equal(grid, w, h, x, rx)) {
            mirror_pairs++;
            if (out_col_flags) {
                out_col_flags[x] |= 2;
                out_col_flags[rx] |= 2;
            }
        }
    }

    /* Exact column deduplication via open-address hash table (O(W) average) */
    int cap = 1;
    while (cap < w * 2) cap <<= 1;
    int32_t *ht_rep = (int32_t *)malloc((size_t)cap * sizeof(int32_t));
    int32_t *ht_hook = (int32_t *)malloc((size_t)cap * sizeof(int32_t));
    if (!ht_rep || !ht_hook) {
        free(ht_rep); free(ht_hook); free(hashes); free(pop); free(cur_warp); free(max_warp);
        return -3;
    }
    for (int i = 0; i < cap; i++) ht_rep[i] = -1;

    int unique_active = 0;
    int dup_savings = 0;
    for (int x = 0; x < w; x++) {
        if (pop[x] == 0) {
            if (out_col_flags) out_col_flags[x] |= 1;
            if (out_col_hook_map) out_col_hook_map[x] = 0; /* 0 = cast out / ground */
            continue;
        }
        uint64_t hval = hashes[x];
        int mask = cap - 1;
        int slot = (int)(hval & (uint64_t)mask);
        int assigned_hook = -1;
        while (ht_rep[slot] >= 0) {
            int rep_col = ht_rep[slot];
            if (hashes[rep_col] == hval && columns_equal(grid, w, h, rep_col, x)) {
                assigned_hook = ht_hook[slot];
                dup_savings++;
                if (out_col_flags) out_col_flags[x] |= 4;
                break;
            }
            slot = (slot + 1) & mask;
        }
        if (assigned_hook < 0) {
            unique_active++;
            assigned_hook = unique_active;
            ht_rep[slot] = x;
            ht_hook[slot] = assigned_hook;
        }
        if (out_col_hook_map) out_col_hook_map[x] = assigned_hook;
    }

    int fold_hooks = unique_active;
    double sym_ratio = (half > 0) ? ((double)mirror_pairs / (double)half) : 0.0;
    if (sym_ratio >= 0.90 && active_cols > 0) {
        int half_limit = (w + 1) / 2;
        if (half_limit < fold_hooks) fold_hooks = half_limit;
    }

    out_stats[0] = (double)w;
    out_stats[1] = (double)active_cols;
    out_stats[2] = (double)dead_cols;
    out_stats[3] = (double)unique_active;
    out_stats[4] = (double)dup_savings;
    out_stats[5] = (double)mirror_pairs;
    out_stats[6] = sym_ratio;
    out_stats[7] = (double)max_warp_float;
    out_stats[8] = (double)max_weft_float;
    out_stats[9] = (double)fold_hooks;

    free(ht_rep);
    free(ht_hook);
    free(hashes);
    free(pop);
    free(cur_warp);
    free(max_warp);
    return 0;
}

DL_EXPORT int dl_pack_1bit(const uint8_t *grid, uint8_t *packed, int w, int h) {
    if (!grid || !packed || w <= 0 || h <= 0) return -1;
    int row_bytes = (w + 7) >> 3;
    memset(packed, 0, (size_t)row_bytes * (size_t)h);
    for (int y = 0; y < h; y++) {
        const uint8_t *srow = grid + (size_t)y * (size_t)w;
        uint8_t *drow = packed + (size_t)y * (size_t)row_bytes;
        for (int x = 0; x < w; x++) {
            if (srow[x]) drow[x >> 3] |= (uint8_t)(1U << (7 - (x & 7)));
        }
    }
    return 0;
}

DL_EXPORT int dl_unpack_1bit(const uint8_t *packed, uint8_t *grid, int w, int h) {
    if (!packed || !grid || w <= 0 || h <= 0) return -1;
    int row_bytes = (w + 7) >> 3;
    for (int y = 0; y < h; y++) {
        const uint8_t *srow = packed + (size_t)y * (size_t)row_bytes;
        uint8_t *drow = grid + (size_t)y * (size_t)w;
        for (int x = 0; x < w; x++) {
            drow[x] = (srow[x >> 3] & (uint8_t)(1U << (7 - (x & 7)))) ? 1 : 0;
        }
    }
    return 0;
}
