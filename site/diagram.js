// All coordinates use the top surface of the plinth as the local origin.
const diagram = (() => {
  const gradient = (id, colors, horizontal = false) =>
    `<linearGradient id="${id}" x2="${horizontal ? 1 : 0.35}" y2="${horizontal ? 0 : 1}">
      ${colors.map((color, i) => `<stop offset="${i / (colors.length - 1)}" stop-color="${color}"/>`).join("")}
    </linearGradient>`;
  const surface = "M-58 -5 -10 -31 Q0 -36 10 -31 L58 -5 Q67 0 58 5 L10 31 Q0 36 -10 31 L-58 5 Q-67 0 -58 -5Z";
  const bevel = "M-62.5 0V11 Q-62.5 14 -58 16 L-10 42 Q0 47 10 42 L58 16 Q62.5 14 62.5 11 V0Z";
  const shades = {
    blue: ["#91e2ff", "#4c9bff", "#2662ec", "#1535b7"],
    gold: ["#ffe99b", "#ffc450", "#fa9328", "#c95412"],
    pink: ["#ffa8c7", "#ff709d", "#ea3973", "#ad1754"],
    aqua: ["#91f3fa", "#44d6e0", "#0cb5cd", "#0472a2"],
    green: ["#a3ffdb", "#46deb3", "#14bc8b", "#008263"],
    purple: ["#d3bcff", "#ab86ff", "#8551ff", "#532cbe"],
  };
  function definitions() {
    return `<defs>
      ${gradient("ceramic", ["#fff", "#fcfdff", "#eaeffa"])}
      ${gradient("edge", ["#9198c0", "#d9ddf1", "#c4cbe6", "#949bc7", "#b6bfde"], true)}
      ${gradient("chip", ["#ad97ff", "#7955ff", "#5529e2"])}
      ${gradient("chipEdge", ["#5133bd", "#7952fe", "#5630df", "#310c9c", "#5832ec"], true)}
      ${gradient("glaze", ["#e0dfff", "#b9b3ff", "#927bfe"])}
      ${gradient("glass", ["#694aed", "#a590ff", "#8872fb", "#5320db", "#7256ee"], true)}
      ${gradient("screen", ["#203f66", "#1f2350"])}
      ${Object.entries(shades)
        .map(([name, c]) => gradient(name, c.slice(0, 3)) + gradient(name + "Side", [c[2], c[3], c[1]], true))
        .join("")}
      <filter id="blur" x="-60%" y="-100%" width="220%" height="300%">
        <feGaussianBlur stdDeviation="6"/>
      </filter>
      <g id="base">
        <path d="${surface}" fill="#585291" opacity=".24" filter="url(#blur)" transform="translate(1 19)"/>
        <path d="${bevel}" fill="url(#edge)" stroke="#8d92ba" stroke-width=".6"/>
        <path d="${surface}" fill="url(#ceramic)" stroke="#c7cce7" stroke-width="1.2"/>
        <path d="${surface}" fill="none" stroke="white" stroke-width="1.6" transform="scale(.96)"/>
        <path d="M-52 1 -9 25 Q0 30 9 25L52 1" fill="none" stroke="#dce1ee"/>
      </g>
    </defs>`;
  }
  function layer(top, edge, y, size = 1) {
    return `<g transform="translate(0 ${y}) scale(${size})">
      <path d="${bevel}" fill="url(#${edge})"/>
      <path d="${surface}" fill="url(#${top})" stroke="#efecff" stroke-width="1"/>
      <path d="M-58 5 -10 31 Q0 36 10 31 L58 5" fill="none" stroke="#fff" stroke-opacity=".45"/>
    </g>`;
  }
  function core() {
    return `<g transform="translate(0 12) scale(1.45)">
      <path d="${surface}" filter="url(#blur)" transform="translate(0 16)" fill="#7850fa" opacity=".45"/>
      ${layer("ceramic", "edge", 0, 1.1)}
      ${layer("glaze", "glass", -8, 1.03)}
      ${layer("ceramic", "glass", -21, 0.96)}
      ${layer("chip", "chipEdge", -35, 0.97)}
      <path d="${surface}" transform="translate(0 -35) scale(.89)" stroke="#d2ceff" stroke-opacity=".43" fill="none"/>
      <path d="M-24 -40 -3 -51Q0 -53 3 -51L24 -40 3 -29Q0 -27 -3 -29Z" fill="#fff"/>
      <path d="M-23 -34 -3 -23 Q0 -21 3 -23L23 -34 M-23 -28 -3 -17 Q0 -15 3 -17L23 -28"
        fill="none" stroke="white" stroke-width="3.5" stroke-linejoin="round" stroke-linecap="round"/>
      ${[0, 1, 2].map((i) => `<circle cx="${31 + i * 5}" cy="${-13 - i * 2.7}" r="1.35" fill="#d1fff9"/>`).join("")}
    </g>`;
  }
  function bar(x, y, h, tone) {
    return `<g transform="translate(${x} ${y})">
      <path d="M-9 ${-h}v${h}l9 5 9-5v-${h}" fill="url(#${tone}Side)"/>
      <path d="M-9 ${-h}v${h}l9 5v-${h}" fill="url(#${tone})"/>
      <path transform="translate(0 -${h})" d="M-9 0 0-5 9 0 0 5Z" fill="${shades[tone][0]}" stroke="${shades[tone][1]}" stroke-width=".6"/>
    </g>`;
  }
  function coins(x, y, count) {
    return `<g transform="translate(${x} ${y})">${Array.from(
      { length: count },
      (_, i) => `
      <g transform="translate(0 ${-i * 10})">
        <path d="M-20 -9V0a20 10 0 0 0 40 0v-9Z" fill="url(#goldSide)" stroke="#df750c" stroke-width=".6"/>
        <ellipse cy="-9" rx="20" ry="10" fill="url(#gold)" stroke="#ffdd86"/>
        <ellipse cy="-9" rx="14" ry="6.5" fill="none" stroke="#e98a17"/>
        <path d="M-14 -1v6m4-5v6" stroke="#fff4b8" stroke-width="2" opacity=".85"/>
      </g>`,
    ).join("")}</g>`;
  }
  const illustrations = {
    task: `<g transform="translate(0 -26) skewY(21)">
      <rect x="-21" y="-36" width="45" height="57" rx="5" fill="#1857d6"/>
      <path d="M-20 -33H8L20 -20V21Q20 26 15 26H-20Q-25 26 -25 21V-28Q-25 -33 -20 -33" fill="url(#blue)" stroke="#3c80ea"/>
      <path d="M8 -33v10q0 4 4 4h8" fill="#ddf7ff"/>
      <path d="M-15 -14h10M-15 -4H9M-15 6H9M-15 16H0" fill="none" stroke="#ecf9ff" stroke-width="3.6" stroke-linecap="round"/>
    </g>`,
    resources: coins(10, -5, 5) + coins(-14, 6, 3),
    strategy: `<g transform="skewY(-10)">
      <path d="M0 3V-19 Q0 -28 -12 -28H-23V-42 M0 -19Q0 -28 12 -28H23V-42 M0 -20V-56" fill="none" stroke="#ba2866" stroke-width="9" stroke-linejoin="round"/>
      <path d="M-2 3V-21 Q-2 -30 -14 -30H-25V-42 M-2 -21Q-2 -30 10 -30H21V-42 M-2 -20V-56" stroke="url(#pink)" stroke-width="7" fill="none"/>
      ${[
        [-25, -45],
        [-2, -60],
        [21, -45],
      ]
        .map(
          ([x, y]) => `<g transform="translate(${x} ${y})">
        <path d="M-9 5 0 -7 3-7 12 5 9 7H-9Z" fill="#ac255c"/>
        <path d="M-9 6 0 -7 9 6Z" fill="url(#pink)" stroke="#ff85ac" stroke-linejoin="round"/>
      </g>`,
        )
        .join("")}
    </g>`,
    workers: `<g transform="translate(0 -20) skewY(9)">
      <path d="M0 -20v-15" stroke="#26679a" stroke-width="3"/>
      <circle cy="-38" r="5.5" fill="url(#aqua)" stroke="#198ea8"/>
      <rect x="-17" y="6" width="34" height="23" rx="9" fill="url(#aquaSide)"/>
      <rect x="-20" y="7" width="32" height="22" rx="9" fill="url(#aqua)"/>
      <rect x="-32" y="-11" width="10" height="19" rx="4" fill="url(#aquaSide)"/>
      <rect x="-22" y="-24" width="51" height="42" rx="12" fill="url(#aquaSide)"/>
      <rect x="-28" y="-22" width="49" height="42" rx="12" fill="url(#aqua)" stroke="#53e1e7" stroke-width="1"/>
      <rect x="23" y="-13" width="10" height="19" rx="4" fill="url(#aqua)"/>
      <rect x="-24" y="-13" width="39" height="25" rx="8" fill="url(#screen)" stroke="#d5ffff" stroke-width="1.4"/>
      <path d="M-13 -4v6M4 -4v6" stroke="#82fffa" stroke-width="5" stroke-linecap="round"/>
    </g>`,
    review: `<g transform="translate(0 -27) skewY(-14)">
      <path d="M-26 -24Q-9 -22 0 -31Q10 -22 26 -24V-6Q26 19 0 32Q-26 19 -26 -6Z" fill="url(#greenSide)"/>
      <path d="M-31 -26Q-14 -24 -5 -33Q5 -24 21 -26V-8Q21 17 -5 30Q-31 17 -31 -8Z" fill="url(#green)" stroke="#62edc1" />
      <path d="m-17 -3 9 9 17-19" stroke="white" fill="none" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/>
    </g>`,
    history: bar(-22, 4, 22, "purple") + bar(0, -2, 37, "purple") + bar(22, -9, 52, "purple"),
  };

  const positions = {
    core: [420, 263],
    task: [248, 109],
    resources: [592, 109],
    strategy: [717, 263],
    workers: [592, 417],
    review: [248, 417],
    history: [123, 263],
  };
  function wires(selected, small) {
    const line = small
      ? "M0 0 100 -56 Q126 -71 126 -88 V-90 Q126 -105 144 -115 L244 -168"
      : "M0 0 60 -34 Q85 -48 85 -67 L85 -93 Q85 -107 102 -116 L172 -154";
    const mid = small
      ? "M0 0 L190 0 246 -23 320 0"
      : "M0 0 77 -10 Q90 -12 101 -18 L120 -28 Q133 -35 147 -27 L182 -7 Q195 0 211 0 H297";
    return Object.keys(positions)
      .slice(1)
      .map((id) => {
        const [x, y] = positions[id];
        const side = y === 263,
          d = side ? mid : line;
        return `<g class="wire ${selected === id || selected === "core" ? "lit" : ""}" transform="translate(420 263) scale(${x > 420 ? 1 : -1} ${y > 263 ? -1 : 1})">
        <path d="${d}"/>
        <path class="trace" d="${d}"/>
        <circle cx="${side ? (small ? 190 : 194) : small ? 126 : 85}" cy="${side ? (small ? 0 : -2) : small ? -88 : -78}" r="4"/>
      </g>`;
      })
      .join("");
  }
  function map(selected, small) {
    const compact = {
      core: [420, 263],
      task: [176, 95],
      resources: [664, 95],
      strategy: [750, 263],
      workers: [664, 431],
      review: [176, 431],
      history: [90, 263],
    };
    return `<svg class="drawing" viewBox="0 0 840 530" role="group" aria-label="Схема связей координатора">
      ${definitions()}
      <g class="traces" opacity="${small ? 0 : 1}">
        ${[1, -1]
          .map((x) =>
            [1, -1]
              .map(
                (y) => `<g transform="translate(420 263) scale(${x} ${y})">
          <path d="M173 154 279 94Q298 83 298 66V0M15 0 65 28Q74 33 74 49V97L105 115"/>
          <path d="M48 6 127 52Q143 60 162 50L183 38Q194 31 203 37L229 52"/>
          <circle cx="229" cy="52" r="3"/>
        </g>`,
              )
              .join(""),
          )
          .join("")}
      </g>
      ${wires(selected, small)}
      ${Object.entries(small ? compact : positions)
        .map(([id, [x, y]]) => {
          const node = nodes[id];
          const center = id === "core";
          const size = small && !center ? 1.17 : 1;
          const labelY = center ? (small ? 112 : 105) : small ? 88 : 72;
          return `<a href="#overview/${id}" class="node ${center ? "central" : ""}" data-node="${id}"
            aria-label="${node.label || node.name}" ${id === selected ? 'aria-current="true"' : ""} transform="translate(${x} ${y})">
          <rect x="-83" y="-84" width="166" height="${labelY + 103}" fill="transparent"/>
          <g transform="scale(${size})">
            <path class="halo" d="${surface}" transform="translate(0 14) scale(${center ? 1.84 : 1.23})"/>
            <g class="object">
              ${center ? core() : `<use href="#base"/><ellipse rx="27" ry="11" cy="1" fill="${shades[node.tone][2]}" opacity=".35" filter="url(#blur)"/>${illustrations[id]}`}
            </g>
          </g>
          <text y="${labelY}" text-anchor="middle">${node.label || node.name}</text>
        </a>`;
        })
        .join("")}
    </svg>`;
  }
  return map;
})();
