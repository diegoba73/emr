import React from 'react';

/** Temporada navideña: del 8 de diciembre al 6 de enero inclusive (hora local). */
export function esTemporadaNavidad(fecha: Date = new Date()): boolean {
  const mes = fecha.getMonth();
  const dia = fecha.getDate();
  return (mes === 11 && dia >= 8) || (mes === 0 && dia <= 6);
}

interface GorroNavidadProps {
  /** Mismo viewBox que el logo: el gorro se ubica en coordenadas del logo. */
  viewBox: string;
  /** Punto del logo donde apoya el gorro, con escala e inclinación. */
  transform: string;
}

/**
 * Gorro decorativo superpuesto a un logo. Copia el encuadre de `object-fit: contain`,
 * así acompaña al logo en cualquier ancho. El contenedor debe ser `position: relative`.
 */
const GorroNavidad: React.FC<GorroNavidadProps> = ({ viewBox, transform }) => (
  <svg
    aria-hidden="true"
    focusable="false"
    data-testid="gorro-navidad"
    viewBox={viewBox}
    preserveAspectRatio="xMidYMid meet"
    style={{
      position: 'absolute',
      inset: 0,
      width: '100%',
      height: '100%',
      overflow: 'visible',
      pointerEvents: 'none',
    }}
  >
    <g transform={transform} strokeLinejoin="round">
      <path
        d="M-42 -6 C-38 -48 -18 -80 12 -82 C38 -83 56 -66 63 -40 C50 -50 40 -52 32 -49 C38 -36 41 -22 42 -6 Z"
        fill="#D42426"
      />
      <path
        d="M32 -49 C24 -58 14 -62 4 -62 C16 -54 25 -36 27 -6 L42 -6 C41 -22 38 -36 32 -49 Z"
        fill="#A8181B"
      />
      <rect x="-51" y="-13" width="102" height="25" rx="12.5" fill="#F8FAFC" stroke="#B6C2D1" strokeWidth="2.5" />
      <circle cx="65" cy="-33" r="13" fill="#F8FAFC" stroke="#B6C2D1" strokeWidth="2.5" />
    </g>
  </svg>
);

export default GorroNavidad;
