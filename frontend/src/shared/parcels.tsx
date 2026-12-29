/** The field-parcel motif: farmland seen from above, divided by bunds. Used for the login page and for cover meters. */

const PLOTS: [string, string][] = [
  ["0,0 210,0 188,120 0,146", "#1d7a4b"], ["216,0 420,0 408,96 194,118", "#2f9a5f"], ["427,0 660,0 640,70 415,95", "#165f3c"], ["667,0 900,0 900,60 647,69", "#3aa768"],
  ["0,152 186,126 170,262 0,300", "#0f5434"], ["193,125 406,103 398,236 177,261", "#f4b223"], ["413,102 638,77 652,214 405,235", "#238551"], ["645,76 900,67 900,196 659,213", "#0e4f31"],
  ["0,307 168,268 180,420 0,452", "#38a064"], ["176,267 396,242 410,392 188,419", "#176840"], ["403,241 652,220 640,372 417,391", "#1268c4"], ["660,219 900,203 900,350 648,371", "#2c9259"],
  ["0,459 180,427 160,600 0,600", "#1a7044"], ["188,426 410,399 420,600 168,600", "#2b8f58"], ["417,398 640,378 662,600 427,600", "#0d4a2e"], ["648,377 900,357 900,600 670,600", "#e3a51d"],
];

export function ParcelArt({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 900 600" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
      <defs>
        <pattern id="rows" width="9" height="9" patternUnits="userSpaceOnUse" patternTransform="rotate(8)"><path d="M0 4.5h9" stroke="#fff" strokeOpacity=".13" strokeWidth="1.6" /></pattern>
        <pattern id="rows2" width="11" height="11" patternUnits="userSpaceOnUse" patternTransform="rotate(84)"><path d="M0 5.5h11" stroke="#06251a" strokeOpacity=".16" strokeWidth="2" /></pattern>
      </defs>
      <rect width="900" height="600" fill="#c9d8bd" />
      {PLOTS.map(([points, colour], i) => (
        <g key={i}>
          <polygon points={points} fill={colour} stroke={colour} strokeWidth="2" strokeLinejoin="round" />
          {colour !== "#1268c4" && <polygon points={points} fill={i % 2 ? "url(#rows)" : "url(#rows2)"} />}
        </g>
      ))}
      <path d="M424 262q24-9 48 0t48 0 48 0 48 0M430 300q24-9 48 0t48 0 48 0 48 0M426 338q24-9 48 0t48 0 48 0 48 0" fill="none" stroke="#fff" strokeOpacity=".4" strokeWidth="4" strokeLinecap="round" />
    </svg>
  );
}

export function SmallField() {
  return (
    <svg className="parcel-art" viewBox="0 0 190 96" aria-hidden="true">
      <g strokeLinejoin="round" strokeWidth="3">
        <path d="M6 30 60 8l-6 34L4 58z" fill="#dff0e3" stroke="#dff0e3" /><path d="m66 8 56-4 2 34-64 4z" fill="#8cc9a1" stroke="#8cc9a1" /><path d="m128 4 56 14-2 26-52-6z" fill="#dff0e3" stroke="#dff0e3" />
        <path d="m4 64 50-16 4 40-48 4z" fill="#8cc9a1" stroke="#8cc9a1" /><path d="m60 48 64-4 4 42-64 4z" fill="#fff1cf" stroke="#fff1cf" /><path d="m130 44 52 6-2 38-46-2z" fill="#dff0e3" stroke="#dff0e3" />
      </g>
      <path d="M94 74V58m0 6c-8 0-10-5-10-10 6 0 10 3 10 10Zm0-4c7 0 9-4 9-9-5 0-9 3-9 9Z" fill="none" stroke="#0c7046" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

const STRIP = [
  "2,8 37,4 34,40 2,42", "41,4 72,6 74,41 38,40", "76,6 113,3 110,38 78,41", "117,3 149,6 152,40 114,38", "153,6 187,4 186,42 156,40",
  "191,4 226,7 222,41 190,42", "230,7 262,3 265,39 226,41", "266,3 302,5 300,42 269,39", "306,5 338,4 342,40 304,42", "342,4 378,8 378,42 346,40",
];

/** Cover that is left, drawn as ten plots: green = still available, pale = already paid out. */
export function ParcelMeter({ share, label }: { share: number; label: string }) {
  const plots = Math.max(0, Math.min(1, share)) * 10;
  return (
    <svg className="parcels" viewBox="0 0 380 46" role="img" aria-label={label}>
      {STRIP.map((points, i) => {
        const part = Math.max(0, Math.min(1, plots - i));
        const left = i * 38 + 2;
        return (
          <g key={i}>
            <polygon points={points} fill="#dbe5da" stroke="#dbe5da" strokeWidth="2" strokeLinejoin="round" />
            {part > 0 && (
              <>
                <clipPath id={`p${i}-${Math.round(part * 100)}`}><rect x={left - 2} y="0" width={40 * part + 1} height="46" /></clipPath>
                <polygon points={points} clipPath={`url(#p${i}-${Math.round(part * 100)})`} fill={i % 3 === 1 ? "#2f9a5f" : "#0c7046"} stroke={i % 3 === 1 ? "#2f9a5f" : "#0c7046"} strokeWidth="2" strokeLinejoin="round" />
              </>
            )}
          </g>
        );
      })}
    </svg>
  );
}

export function Logo() {
  return (
    <svg viewBox="0 0 48 48" aria-hidden="true">
      <path d="M24 3 42 9v14c0 11-7.4 18.4-18 22C13.400 41.400 6 34 6 23V9z" fill="#f4b223" />
      <path d="M24 7.200 38.200 12v11c0 8.800-5.600 14.700-14.200 17.900C15.400 37.700 9.800 31.800 9.800 23V12z" fill="#0b5a39" />
      <path d="M10 24.500 23 21v19.500C15.300 37.400 10.300 32 10 24.500z" fill="#2f9a5f" /><path d="M25 20.500 38 17v6c0 8.300-5 14-13 17.400z" fill="#8cc9a1" />
      <path d="M24 32V15m0 6.500c-6 0-7.500-4-7.500-8 4.800 0 7.500 2.600 7.500 8Zm0-3.500c5 0 6.500-3.500 6.500-7-4 0-6.500 2.300-6.500 7Z" fill="#fff" stroke="#fff" strokeWidth="1.400" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
