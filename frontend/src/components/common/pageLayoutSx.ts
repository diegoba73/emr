import { alpha, type SxProps, type Theme } from '@mui/material/styles';

/**
 * Tokens de presentación compartidos por listados y formularios EMR / portal.
 * El padding de página lo da AppLayout: las pantallas no suman otro contenedor con padding.
 * Son objetos planos (`satisfies`) para poder combinarlos con spread: `{ ...sectionSx, mb: 0 }`.
 */

/** Superficie con borde fino (filtros, tablas, secciones). Usar con `<Paper variant="outlined">`. */
export const surfaceSx = {
  borderRadius: '12px',
  bgcolor: 'background.paper',
} satisfies SxProps<Theme>;

/** Barra de filtros compacta y adaptable: los controles envuelven sin desbordar. */
export const filterBarSx = {
  ...surfaceSx,
  p: { xs: 1.25, sm: 1.5 },
  mb: 2,
  display: 'flex',
  flexWrap: 'wrap',
  alignItems: 'center',
  gap: 1.5,
  '& > .MuiFormControl-root, & > .MuiTextField-root, & > .MuiAutocomplete-root': {
    minWidth: { xs: '100%', sm: 180 },
  },
} satisfies SxProps<Theme>;

/** Contenedor de tabla: borde, sin sombra; el scroll horizontal va en el TableContainer. */
export const tableSurfaceSx = {
  ...surfaceSx,
  width: '100%',
  overflow: 'hidden',
  mb: 2,
} satisfies SxProps<Theme>;

/** Sección de formulario / ficha con título interno. */
export const sectionSx = {
  ...surfaceSx,
  p: { xs: 1.5, sm: 2 },
  mb: 2,
} satisfies SxProps<Theme>;

/** Título de sección (h2 visual de 1 rem). */
export const sectionTitleSx = {
  fontSize: '1rem',
  fontWeight: 600,
  lineHeight: 1.35,
  mb: 1.5,
} satisfies SxProps<Theme>;

/** Estado vacío centrado y sobrio. */
export const emptyStateSx = {
  py: 4,
  px: 2,
  textAlign: 'center',
  color: 'text.secondary',
} satisfies SxProps<Theme>;

/**
 * Contenedor del mensaje dentro de la celda de vacío (`colSpan`) de tablas con scroll horizontal.
 * La celda ocupa todo el ancho de la tabla (puede ser mayor que la pantalla): el mensaje queda
 * anclado a la izquierda del área visible y limitado al ancho del viewport, con salto de línea.
 * Usar solo en la celda de vacío, no en celdas de datos.
 */
export const emptyStateMessageSx = {
  position: 'sticky',
  left: 0,
  boxSizing: 'border-box',
  width: 'min(100%, calc(100vw - 80px))',
  textAlign: 'center',
  whiteSpace: 'normal',
  overflowWrap: 'anywhere',
} satisfies SxProps<Theme>;

/** Paginación alineada con la tabla; en teléfono envuelve en lugar de desbordar. */
export const paginationSx = {
  '& .MuiTablePagination-toolbar': { flexWrap: 'wrap', px: { xs: 1, sm: 2 } },
} satisfies SxProps<Theme>;

/** Icono de acceso operativo (cuadro tenue con acento del tema; legible en claro/oscuro). */
export const accessIconSx = {
  width: 40,
  height: 40,
  flexShrink: 0,
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  borderRadius: '10px',
  color: 'primary.main',
  bgcolor: (t: Theme) => alpha(t.palette.primary.main, t.palette.mode === 'dark' ? 0.16 : 0.08),
  '& svg': { fontSize: 22 },
} satisfies SxProps<Theme>;

/**
 * Botón de icono de acción primaria en tablas (p. ej. abrir ficha): contorno de acento
 * en lugar de relleno, para conservar contraste en modo oscuro.
 */
export const rowPrimaryIconButtonSx = {
  color: 'primary.main',
  border: 1,
  borderColor: (t: Theme) => alpha(t.palette.primary.main, 0.5),
  '&:hover': {
    bgcolor: (t: Theme) => alpha(t.palette.primary.main, t.palette.mode === 'dark' ? 0.18 : 0.08),
    borderColor: 'primary.main',
  },
} satisfies SxProps<Theme>;
