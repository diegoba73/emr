import React from 'react';

/** Alto que ocupa la guirnalda; sirve para reservarle lugar arriba del contenido. */
export const ALTO_GUIRNALDA = 72;

// Medidas del dibujo; el patrón lo reduce para que entre en ALTO_GUIRNALDA.
const ALTO_DIBUJO = 90;
const ESCALA = ALTO_GUIRNALDA / ALTO_DIBUJO;
const TRAMO = 260;
const CAIDA = 34;
const BORDE = 10;

/** Altura de la guirnalda en x: cuelga en curva entre moño y moño. */
const alturaEn = (x: number) => BORDE + CAIDA * (1 - (2 * x / TRAMO - 1) ** 2);
const inclinacionEn = (x: number) =>
  (Math.atan((-4 * CAIDA * (2 * x / TRAMO - 1)) / TRAMO) * 180) / Math.PI;

const VERDES = ['#2E7D46', '#4C9F5B', '#1F6138', '#6DB56F'];
const HOJAS = Array.from({ length: 53 }, (_, i) => {
  const x = i * 5;
  const lado = i % 2 === 0 ? 1 : -1;
  return {
    x,
    y: alturaEn(x),
    giro: inclinacionEn(x) + lado * (38 + ((i * 17) % 30)),
    escala: 0.85 + ((i * 7) % 5) * 0.08,
    color: VERDES[(i * 3) % VERDES.length],
  };
});

const Hoja: React.FC<{ color: string }> = ({ color }) => (
  <>
    <path d="M0 0 C4 -6 13 -6 18 0 C13 5 4 5 0 0 Z" fill={color} />
    <path d="M2 0 L15 0" stroke="#FFFFFF" strokeOpacity="0.28" strokeWidth="0.8" />
  </>
);

const Baya: React.FC<{ cx: number; cy: number; r: number; color: string }> = ({ cx, cy, r, color }) => (
  <>
    <circle cx={cx} cy={cy} r={r} fill={color} />
    <circle cx={cx - r * 0.3} cy={cy - r * 0.35} r={r * 0.28} fill="#FFFFFF" fillOpacity="0.85" />
  </>
);

/** Ramito de muérdago: hojas alargadas de a pares y bayas blancas. */
const Muerdago: React.FC<{ transform: string }> = ({ transform }) => (
  <g transform={transform}>
    <path d="M0 -4 L0 10" stroke="#5B7F3A" strokeWidth="2" strokeLinecap="round" />
    {[150, 30, 112, 68].map((giro, i) => (
      <g key={giro} transform={`translate(0 ${i < 2 ? 4 : 8}) rotate(${giro})`}>
        <path d="M0 0 C5 -5 17 -7 23 -1 C19 6 6 5 0 0 Z" fill={i < 2 ? '#8DBB63' : '#A9CF7C'} />
        <path d="M3 0 L18 -0.5" stroke="#5B7F3A" strokeOpacity="0.6" strokeWidth="0.8" />
      </g>
    ))}
    <Baya cx={-4.5} cy={8} r={4} color="#F4F1E4" />
    <Baya cx={4.5} cy={8} r={4} color="#FFFDF3" />
    <Baya cx={0} cy={14} r={4} color="#F4F1E4" />
  </g>
);

const Mono: React.FC<{ x: number }> = ({ x }) => (
  <g transform={`translate(${x} ${BORDE + 5})`} strokeLinejoin="round">
    <path d="M-2 2 L-13 31 L-6 28 L-2 34 L3 4 Z" fill="#A8181B" />
    <path d="M2 2 L13 31 L6 28 L2 34 L-3 4 Z" fill="#B91C1F" />
    <path d="M0 0 C-9 -14 -25 -13 -25 -1 C-25 11 -9 11 0 0 Z" fill="#D42426" />
    <path d="M0 0 C9 -14 25 -13 25 -1 C25 11 9 11 0 0 Z" fill="#D42426" />
    <path d="M-4 0 C-10 -6 -18 -7 -19 -1 C-18 5 -10 4 -4 0 Z" fill="#A8181B" />
    <path d="M4 0 C10 -6 18 -7 19 -1 C18 5 10 4 4 0 Z" fill="#A8181B" />
    <rect x="-5.5" y="-6" width="11" height="12" rx="4" fill="#EF4444" />
  </g>
);

const Esfera: React.FC<{ x: number; color: string }> = ({ x, color }) => (
  <g transform={`translate(${x} ${alturaEn(x) + 6})`}>
    <path d="M0 -4 L0 5" stroke="#E9C46A" strokeWidth="1.2" />
    <rect x="-3" y="4" width="6" height="4" rx="1" fill="#E9C46A" />
    <Baya cx={0} cy={15} r={8} color={color} />
  </g>
);

/**
 * Guirnalda decorativa a todo el ancho, contra el borde superior.
 * Un tramo se repite como patrón centrado: es simétrica en cualquier ancho.
 * El contenedor debe ser `position: relative`.
 */
const GuirnaldaNavidad: React.FC = () => (
  <svg
    aria-hidden="true"
    focusable="false"
    data-testid="guirnalda-navidad"
    width="100%"
    height={ALTO_GUIRNALDA}
    style={{ position: 'absolute', top: 0, left: 0, pointerEvents: 'none' }}
  >
    <defs>
      <pattern
        id="guirnalda-navidad"
        width={TRAMO}
        height={ALTO_DIBUJO}
        patternUnits="userSpaceOnUse"
        patternTransform={`scale(${ESCALA})`}
      >
        <path
          d={`M0 ${BORDE} Q${TRAMO / 2} ${BORDE + CAIDA * 2} ${TRAMO} ${BORDE}`}
          fill="none"
          stroke="#1B4D2E"
          strokeWidth="5"
        />
        {HOJAS.map(({ x, y, giro, escala, color }) => (
          <g key={x} transform={`translate(${x} ${y}) rotate(${giro}) scale(${escala})`}>
            <Hoja color={color} />
            <g transform="rotate(180)">
              <Hoja color={color} />
            </g>
          </g>
        ))}
        <Esfera x={66} color="#E0A526" />
        <Esfera x={194} color="#D42426" />
        {[34, 98, 162, 226].map((x) => (
          <React.Fragment key={x}>
            <Baya cx={x - 4} cy={alturaEn(x) + 1} r={3.6} color="#D42426" />
            <Baya cx={x + 3} cy={alturaEn(x) - 2} r={3.6} color="#EF4444" />
            <Baya cx={x + 1} cy={alturaEn(x) + 5} r={3.6} color="#C81E21" />
          </React.Fragment>
        ))}
        <Muerdago transform={`translate(${TRAMO / 2} ${alturaEn(TRAMO / 2) + 5}) scale(1.25)`} />
        <Mono x={0} />
        <Mono x={TRAMO} />
      </pattern>
    </defs>
    <svg x="50%" overflow="visible">
      <rect x={-TRAMO * 20} width={TRAMO * 40} height={ALTO_GUIRNALDA} fill="url(#guirnalda-navidad)" />
    </svg>
  </svg>
);

export default GuirnaldaNavidad;
