#!/usr/bin/env python3
"""Draw the Extra Codecs icon following the elementary HIG (docs.elementary.io/hig/reference/iconography):
distinctive silhouette (an open clapperboard, tilted backward), 1px outline 30% darker than the primary colour, a 1px inner
highlight brighter at top and bottom, a three-stop gradient drop shadow with radial bookends, a pictogram shadow
(black 15% one pixel down plus a 1px 7% stroke), light from above, elementary palette colours."""
import sys

def icon(size):
    s = size / 128.0
    # geometry in 128-space, scaled; the 1px strokes stay 1px at every size
    def n(v): return f"{v * s:.2f}".rstrip("0").rstrip(".")
    px = 1.0  # one pixel in output units
    W = size
    left, right = 12, 116
    bottom = 113              # baseline: 9px margin + shadow room at 128 (HIG: baseline 9, x-height 104)
    bar_top, bar_h = 46, 14
    body_top = bar_top + bar_h - 2
    hinge = (left + 6, bar_top)
    angle = -8                # tilted backward: the arm rises away from the hinge
    stripe_w, stripe_gap = 14, 14
    stripes = []
    x = left - 20
    while x < right + 20:
        stripes.append(f'<polygon points="{n(x)},{n(bar_top + bar_h)} {n(x + 16)},{n(bar_top)} {n(x + 16 + stripe_w)},{n(bar_top)} {n(x + stripe_w)},{n(bar_top + bar_h)}" fill="#333333"/>')
        x += stripe_w + stripe_gap
    stripes = "\n        ".join(stripes)
    play = [(55, 72), (55, 101), (83, 86.5)]
    pts = lambda dy=0: " ".join(f"{n(a)},{n(b + dy / s)}" for a, b in play)
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{W}" viewBox="0 0 {W} {W}">
  <defs>
    <linearGradient id="body" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#667885"/>
      <stop offset="1" stop-color="#273445"/>
    </linearGradient>
    <linearGradient id="hl" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#fff" stop-opacity=".55"/>
      <stop offset=".12" stop-color="#fff" stop-opacity=".18"/>
      <stop offset=".88" stop-color="#fff" stop-opacity=".18"/>
      <stop offset="1" stop-color="#fff" stop-opacity=".4"/>
    </linearGradient>
    <linearGradient id="play" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#64baff"/>
      <stop offset="1" stop-color="#3689e6"/>
    </linearGradient>
    <linearGradient id="shadow" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#000" stop-opacity="0"/>
      <stop offset=".45" stop-color="#000" stop-opacity=".75"/>
      <stop offset="1" stop-color="#000" stop-opacity="0"/>
    </linearGradient>
    <radialGradient id="shadow-l" cx="1" cy=".5" r=".5" fx="1" fy=".5">
      <stop offset="0" stop-color="#000" stop-opacity=".75"/>
      <stop offset="1" stop-color="#000" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="shadow-r" cx="0" cy=".5" r=".5" fx="0" fy=".5">
      <stop offset="0" stop-color="#000" stop-opacity=".75"/>
      <stop offset="1" stop-color="#000" stop-opacity="0"/>
    </radialGradient>
    <clipPath id="bar-clip"><rect x="{n(left)}" y="{n(bar_top)}" width="{n(right - left)}" height="{n(bar_h)}" rx="{n(3)}"/></clipPath>
    <g id="bar">
      <rect x="{n(left)}" y="{n(bar_top)}" width="{n(right - left)}" height="{n(bar_h)}" rx="{n(3)}" fill="#fafafa"/>
      <g clip-path="url(#bar-clip)">
        {stripes}
      </g>
      <rect x="{n(left) if False else n(left + 0.5 / s)}" y="{n(bar_top + 0.5 / s)}" width="{n(right - left - 1 / s)}" height="{n(bar_h - 1 / s)}" rx="{n(2.5)}" fill="none" stroke="#fff" stroke-opacity=".5" stroke-width="{px}" vector-effect="non-scaling-stroke"/>
      <rect x="{n(left + 0.5 / s)}" y="{n(bar_top + 0.5 / s)}" width="{n(right - left - 1 / s)}" height="{n(bar_h - 1 / s)}" rx="{n(2.5)}" fill="none" stroke="#1a1a1a" stroke-opacity=".55" stroke-width="{px}" vector-effect="non-scaling-stroke"/>
    </g>
  </defs>

  <!-- drop shadow: a three-stop gradient rectangle bookended by two radial ones, 60% -->
  <g opacity=".6">
    <rect x="{n(left + 8)}" y="{n(bottom)}" width="{n(right - left - 16)}" height="{n(9)}" fill="url(#shadow)"/>
    <rect x="{n(left)}" y="{n(bottom)}" width="{n(8)}" height="{n(9)}" fill="url(#shadow-l)"/>
    <rect x="{n(right - 8)}" y="{n(bottom)}" width="{n(8)}" height="{n(9)}" fill="url(#shadow-r)"/>
  </g>

  <!-- the slate -->
  <path d="M{n(left)},{n(body_top)} H{n(right)} V{n(bottom - 4)} Q{n(right)},{n(bottom)} {n(right - 4)},{n(bottom)} H{n(left + 4)} Q{n(left)},{n(bottom)} {n(left)},{n(bottom - 4)} Z" fill="url(#body)"/>
  <path d="M{n(left + 0.5 / s)},{n(body_top)} H{n(right - 0.5 / s)} V{n(bottom - 4)} Q{n(right - 0.5 / s)},{n(bottom - 0.5 / s)} {n(right - 4)},{n(bottom - 0.5 / s)} H{n(left + 4)} Q{n(left + 0.5 / s)},{n(bottom - 0.5 / s)} {n(left + 0.5 / s)},{n(bottom - 4)} Z" fill="none" stroke="#323f4c" stroke-opacity=".7" stroke-width="{px}" vector-effect="non-scaling-stroke"/>
  <path d="M{n(left + 1.5 / s)},{n(body_top + 1 / s)} H{n(right - 1.5 / s)} V{n(bottom - 4)} Q{n(right - 1.5 / s)},{n(bottom - 1.5 / s)} {n(right - 4)},{n(bottom - 1.5 / s)} H{n(left + 4)} Q{n(left + 1.5 / s)},{n(bottom - 1.5 / s)} {n(left + 1.5 / s)},{n(bottom - 4)} Z" fill="none" stroke="url(#hl)" stroke-width="{px}" vector-effect="non-scaling-stroke"/>

  <!-- the fixed striped bar, then the raised arm (tilted backward, hinged at the left) -->
  <use href="#bar"/>
  <g transform="rotate({angle} {n(hinge[0])} {n(bar_top - 3)}) translate(0 {n(-bar_h - 3)})"><use href="#bar"/></g>
  <circle cx="{n(hinge[0])}" cy="{n(bar_top - 1)}" r="{n(3.2)}" fill="#7e8087" stroke="#323f4c" stroke-opacity=".7" stroke-width="{px}" vector-effect="non-scaling-stroke"/>

  <!-- the play glyph: a 1px lower shadow (15%) and a 1px outline shadow (7%) -->
  <polygon points="{pts(1)}" fill="#000" fill-opacity=".15" stroke="#000" stroke-opacity=".07" stroke-width="{px}" vector-effect="non-scaling-stroke" stroke-linejoin="round"/>
  <polygon points="{pts()}" fill="url(#play)" stroke="#0d52bf" stroke-opacity=".7" stroke-width="{px}" vector-effect="non-scaling-stroke" stroke-linejoin="round"/>
</svg>
'''

if __name__ == "__main__":
    size = int(sys.argv[1])
    sys.stdout.write(icon(size))
