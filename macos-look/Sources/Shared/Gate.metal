#include <metal_stdlib>
using namespace metal;

// Every field is a 4-byte float so the Swift struct in Renderer.swift has the same layout.
struct U {
    float resX, resY;
    float time;
    float hue;         // radians
    float detail;      // 0...1
    float brightness;  // 0...1
    float pool;        // pool of light, 0...1
    float energy;      // extra ripple energy while the gate opens
    float light;       // light the open gate throws on the hall
    float spin;        // inner track rotation, radians
    float burst;       // 0...1 through the opening surge; >= 1 means none
    float fade;        // 0...1 fade to black, with a point of light at the end
    float lit[9];      // clamp lights
};

struct VOut {
    float4 pos [[position]];
    float2 uv;
};

vertex VOut vmain(uint vid [[vertex_id]]) {
    float2 p = float2((vid << 1) & 2, vid & 2);
    VOut o;
    o.pos = float4(p * 2.0 - 1.0, 0.0, 1.0);
    o.uv = float2(p.x, 1.0 - p.y);
    return o;
}

constant float TAU = 6.2831853;

static float3 hsl(float h, float s, float l) {
    float3 k = fmod(float3(0.0, 8.0, 4.0) + h / 30.0, 12.0);
    float a = s * min(l, 1.0 - l);
    return l - a * clamp(min(k - 3.0, 9.0 - k), -1.0, 1.0);
}
static float hash11(float n) { return fract(sin(n * 127.1) * 43758.5453); }
static float hash21(float2 p) {
    p = fract(p * float2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}
static float vnoise(float2 p) {
    float2 i = floor(p), f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash21(i), hash21(i + float2(1, 0)), f.x),
               mix(hash21(i + float2(0, 1)), hash21(i + float2(1, 1)), f.x), f.y);
}
static float3 hueRotate(float3 c, float a) {
    float k = cos(a), s = sin(a);
    float3x3 m = float3x3(
        float3(0.299 + 0.701 * k + 0.168 * s, 0.299 - 0.299 * k - 0.328 * s, 0.299 - 0.300 * k + 1.250 * s),
        float3(0.587 - 0.587 * k + 0.330 * s, 0.587 + 0.413 * k + 0.035 * s, 0.587 - 0.588 * k - 1.050 * s),
        float3(0.114 - 0.114 * k - 0.497 * s, 0.114 - 0.114 * k + 0.292 * s, 0.114 + 0.886 * k - 0.203 * s));
    return clamp(m * c, 0.0, 1.0);
}
// Coverage of a line of half-width hw at distance d, never thinner than a pixel.
static float stroke(float d, float hw, float pw) {
    float w = max(hw, pw * 0.75);
    return 1.0 - smoothstep(w - pw, w + pw, d);
}
static float segDist(float2 p, float2 a, float2 b) {
    float2 pa = p - a, ba = b - a;
    float h = clamp(dot(pa, ba) / max(dot(ba, ba), 1e-6), 0.0, 1.0);
    return length(pa - ba * h);
}

static float3 hall(float2 px, float2 res, float light, float t, float detail) {
    float w = res.x, h = res.y;
    float y = px.y / h;
    float3 col = mix(hsl(216, 0.24, 0.10), hsl(222, 0.28, 0.04), smoothstep(0.0, 1.0, y * 1.2));
    float lw = max(0.6, w / 700.0);
    float cw = w / 12.0;
    float dx = abs(fract(px.x / cw + 0.5) - 0.5) * cw;
    if (px.y < h * 0.82 && px.y > 0.0) col += float3(0.63, 0.71, 0.82) * 0.06 * stroke(dx, lw * 0.5, 1.0);
    col += float3(0.63, 0.71, 0.82) * 0.06 * stroke(abs(px.y - h * 0.12), lw * 0.5, 1.0);
    col += float3(0.63, 0.71, 0.82) * 0.06 * stroke(abs(px.y - h * 0.82), lw * 0.5, 1.0);
    // Ramp up to the ring.
    if (px.y > h * 0.82) {
        float sp = (px.y - h * 0.82) / (h * 0.18);
        float x0 = w * (0.42 - 0.14 * sp), x1 = w * (0.58 + 0.14 * sp);
        if (px.x > x0 && px.x < x1) col += float3(0.47, 0.53, 0.63) * 0.08;
        for (int k = 1; k < 5; k++) {
            float yy = h * 0.82 + h * 0.18 * float(k) / 5.0;
            float sk = (yy - h * 0.82) / (h * 0.18);
            if (px.x > w * (0.42 - 0.14 * sk) && px.x < w * (0.58 + 0.14 * sk))
                col += float3(0.63, 0.71, 0.82) * 0.06 * stroke(abs(px.y - yy), lw * 0.5, 1.0);
        }
    }
    // Overhead lamps.
    for (int m = 0; m < 5; m++) {
        float x0 = w * (0.12 + float(m) * 0.19);
        if (px.x > x0 && px.x < x0 + w * 0.06 && px.y > h * 0.05 && px.y < h * 0.062) col += float3(0.78, 0.84, 0.92) * 0.10;
    }
    if (light > 0.0) {
        float d = length(px - float2(w * 0.5, h * 0.60));
        col += hsl(205, 0.9, 0.6) * 0.30 * light * (1.0 - smoothstep(h * 0.1, h * 0.95, d));
        for (int r = 0; r < 6; r++) {
            float yy = h * (0.86 + float(r) * 0.025);
            float xx = w * 0.5 + sin(t * 1.3 + float(r) * 1.7) * w * 0.06;
            if (abs(px.x - xx) < w * 0.08 && px.y > yy && px.y < yy + h * 0.006) col += hsl(200, 0.9, 0.7) * 0.08 * light;
        }
    }
    // Drifting dust.
    float2 cell = floor(float2(px.x - t * w * 0.004, px.y) / 3.0);
    float speck = step(0.9993 - 0.0008 * detail, hash21(cell)) * step(px.y, h * 0.8);
    col += float3(0.78, 0.86, 1.0) * speck * (0.06 + 0.08 * light);
    return col;
}

fragment float4 fmain(VOut in [[stage_in]], constant U &u [[buffer(0)]]) {
    float2 res = float2(u.resX, u.resY);
    float2 px = in.uv * res;
    float t = u.time;
    float3 col = hall(px, res, u.light, t, u.detail);

    float Rpx = res.y * 0.33;
    float pw = 1.0 / Rpx;
    float2 q = (px - float2(res.x * 0.5, res.y * 0.52)) / Rpx;
    float r = length(q);
    float ang = atan2(q.y, q.x);
    float ri = 0.66;

    // Dark well, then the pool of light.
    if (r < ri) col = mix(col, float3(0.016, 0.031, 0.055), 0.55);
    if (r < ri && u.pool > 0.0) {
        float g = clamp(length(q - float2(0.0, -0.15 * ri)) / ri, 0.0, 1.0);
        float3 c0 = hsl(195, 0.95, 0.82), c1 = hsl(205, 0.90, 0.58), c2 = hsl(218, 0.85, 0.30);
        float3 pc = g < 0.45 ? mix(c0, c1, g / 0.45) : mix(c1, c2, (g - 0.45) / 0.55);
        col = mix(col, pc, u.pool);
        int n = int(8.0 + u.detail * 12.0);
        float lwp = (0.018 + u.energy * 0.03) * ri;
        float3 add = float3(0.0);
        for (int i = 0; i < 20; i++) {
            if (i >= n) break;
            float fi = float(i);
            float z = fract(fi / float(n) + t * 0.06);
            float al = u.pool * (0.06 + 0.07 * sin(fi * 2.1 + t * 1.7)) * (1.0 + u.energy * 2.5) * (1.0 - z * 0.6);
            float2 off = float2(sin(t * 0.7 + fi), cos(t * 0.6 + fi)) * ri * 0.02;
            float rr = ri * z * (1.0 + 0.03 * sin(t * 1.3 + fi));
            add += hsl(192, 1.0, 0.88) * max(al, 0.0) * stroke(abs(length(q - off) - rr), lwp * 0.5, pw);
        }
        float caustic = 0.5 + 0.5 * sin(q.x * 9.0 + t * 0.4) * sin(q.y * 8.0 - t * 0.3);
        add += hsl(190, 1.0, 0.92) * 0.035 * caustic * u.pool * (0.5 + u.detail);
        col += add;
    }

    // Ring body, inner track, bevels.
    float R1 = 1.0, R0 = 0.8;
    if (r <= R1 && r >= R0) {
        float lit = 0.5 + 0.5 * dot(q / max(r, 1e-4), normalize(float2(-0.6, -0.8)));
        float3 metal = mix(hsl(215, 0.14, 0.14), hsl(210, 0.10, 0.52), pow(lit, 1.4) * 0.8 + 0.1 * (1.0 - (r - R0) / (R1 - R0)));
        metal *= 0.9 + 0.2 * vnoise(float2(ang * 90.0, r * 40.0));
        col = metal;
    }
    if (r < R0 && r > ri) col = hsl(214, 0.12, 0.22);
    col *= 1.0 - 0.55 * stroke(abs(r - R1), 0.006, pw);
    col *= 1.0 - 0.55 * stroke(abs(r - R0), 0.006, pw);
    col *= 1.0 - 0.50 * stroke(abs(r - ri), 0.006, pw);
    col += 0.08 * stroke(abs(r - 0.9), 0.006, pw);

    // Inner track: 36 glyph cells that turn with spin.
    if (r > ri && r < R0) {
        float cellA = TAU / 36.0;
        float a2 = ang - u.spin;
        float idx = floor(a2 / cellA);
        float la = a2 - (idx + 0.5) * cellA;
        float2 lp = float2(la * 0.73, r - 0.73);   // tangent, radial; R units
        float gs = 0.04;
        float cid = fmod(idx + 360.0, 36.0);
        int np = 3 + int(hash11(cid * 3.7) * 3.0);
        float dmin = 1e9;
        float2 prev = float2(0.0);
        for (int j = 0; j < 5; j++) {
            if (j >= np) break;
            float2 pt = (float2(hash11(cid * 9.1 + float(j) * 1.3), hash11(cid * 5.3 + float(j) * 2.9)) * 2.0 - 1.0) * gs;
            if (j > 0) dmin = min(dmin, segDist(lp, prev, pt));
            prev = pt;
        }
        float2 p0 = (float2(hash11(cid * 9.1), hash11(cid * 5.3)) * 2.0 - 1.0) * gs;
        float dot0 = hash11(cid * 11.0) < 0.5 ? stroke(length(lp - p0), gs * 0.25, pw) : 0.0;
        float gl = max(stroke(dmin, 0.003, pw), dot0);
        col = mix(col, hsl(205, 0.15, 0.62), 0.75 * gl);
        float dcell = abs(la) * 0.73;
        col *= 1.0 - 0.3 * stroke(cellA * 0.5 * 0.73 - dcell, 0.002, pw);
    }

    // Nine clamps; the lit ones glow orange.
    {
        float k = floor((ang + 1.5707963) / (TAU / 9.0) + 0.5);
        float a = -1.5707963 + k * TAU / 9.0;
        float2 d = q - float2(cos(a), sin(a)) * 0.93;
        float2 ax = float2(-cos(a), -sin(a));          // inward
        float2 tg = float2(-sin(a), cos(a));
        float2 lp = float2(dot(d, tg), dot(d, ax));   // x tangent, y inward
        float s = 0.11;
        int ki = int(fmod(k + 9.0, 9.0));
        float L = u.lit[ki];
        float ty = (lp.y + s * 0.55) / (s * 1.3);        // 0 at outer edge, 1 at inner
        float halfW = mix(s, s * 0.45, clamp(ty, 0.0, 1.0));
        float inside = (ty >= 0.0 && ty <= 1.0) ? 1.0 - smoothstep(halfW - pw, halfW + pw, abs(lp.x)) : 0.0;
        col = mix(col, hsl(212, 0.10, 0.40), inside);
        float edge = inside * (1.0 - (1.0 - smoothstep(halfW - 0.012, halfW, abs(lp.x))) * 0.0);
        float tyl = (lp.y + s * 0.35) / (s * 0.85);
        float hwl = mix(s * 0.55, 0.0, clamp(tyl, 0.0, 1.0));
        float tri = (tyl >= 0.0 && tyl <= 1.0) ? 1.0 - smoothstep(hwl - pw, hwl + pw, abs(lp.x)) : 0.0;
        float3 off = float3(0.12, 0.08, 0.06);
        float3 on = hsl(24, 1.0, 0.45 + 0.2 * L);
        col = mix(col, L > 0.0 ? mix(off, on, 0.35 + 0.65 * L) : off, tri * inside);
        float glow = exp(-pow(length(d) / (s * 1.4), 2.0));
        col += hsl(28, 1.0, 0.6) * 0.55 * L * glow;
        (void)edge;
    }

    // Opening surge: flash in the well, then a wave past the ring.
    if (u.burst < 1.0) {
        float b = u.burst;
        float f = sin(3.14159 * clamp(b / 0.18, 0.0, 1.0));
        float ext = sin(3.14159 * clamp((b - 0.08) / 0.52, 0.0, 1.0));
        if (f > 0.0 && r < ri) col += mix(hsl(200, 1.0, 0.8) * 0.6, float3(0.9), 1.0 - r / ri) * f;
        if (ext > 0.0) {
            float R2 = ri * (1.0 + 1.15 * ext) * (1.0 + 0.07 * sin(ang * 7.0 + t * 9.0) + 0.05 * sin(ang * 13.0 - t * 7.0));
            float g = clamp((r - ri * 0.1) / max(R2 * 1.05 - ri * 0.1, 1e-3), 0.0, 1.0);
            float3 gc = g < 0.5 ? mix(float3(1.0), hsl(198, 1.0, 0.72), g / 0.5) : hsl(210, 1.0, 0.55);
            float ga = g < 0.5 ? mix(0.85, 0.75, g / 0.5) : mix(0.75, 0.0, (g - 0.5) / 0.5);
            col += gc * ga * ext * (r < R2 * 1.05 ? 1.0 : 0.0);
        }
    }

    col *= 1.0 - (1.0 - u.brightness) * 0.8;
    col = hueRotate(clamp(col, 0.0, 1.0), u.hue);

    // Fade to black; a point of light rides out the last of it.
    if (u.fade > 0.0) {
        col *= 1.0 - u.fade;
        float pa = sin(3.14159 * clamp((u.fade - 0.5) / 0.5, 0.0, 1.0));
        float pr = length(px - float2(res.x * 0.5, res.y * 0.52)) / (res.y * 0.07);
        col += hsl(205, 1.0, 0.85) * pa * exp(-pr * pr * 2.0) * step(u.fade, 0.9999);
    }
    return float4(clamp(col, 0.0, 1.0), 1.0);
}
