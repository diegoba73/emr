import React from 'react';
import { Box } from '@mui/material';
import { useTheme } from '@mui/material/styles';
import GorroNavidad, { esTemporadaNavidad } from './GorroNavidad';

interface InstitutionalLogosProps {
  /** Alto máximo de la franja (el ancho se adapta al contenedor). */
  height?: number;
  className?: string;
  /** `compact` sidebar; `login` más aire. */
  variant?: 'compact' | 'login';
}

function publicAsset(file: string): string {
  const base = (process.env.PUBLIC_URL || '').replace(/\/$/, '');
  return `${base}/${file}`;
}

interface LogoInstitucionalProps {
  src: string;
  alt: string;
  height: number;
  maxWidth: string;
  gorro?: React.ReactNode;
}

const LogoInstitucional: React.FC<LogoInstitucionalProps> = ({ src, alt, height, maxWidth, gorro }) => {
  const celda = { height, maxWidth, flex: '1 1 0', minWidth: 0 };
  const imagen = { objectFit: 'contain', display: 'block', backgroundColor: 'transparent' } as const;

  if (!gorro) {
    return <Box component="img" src={src} alt={alt} sx={{ ...celda, ...imagen, width: 'auto' }} />;
  }
  return (
    <Box sx={{ ...celda, position: 'relative' }}>
      <Box component="img" src={src} alt={alt} sx={{ ...imagen, width: '100%', height: '100%' }} />
      {gorro}
    </Box>
  );
};

/**
 * Par institucional: ICPL (SVG) | CEHTA (marca oficial, PNG transparente).
 * Siempre en fila; se adapta al ancho del contenedor.
 * En el login, cada logo lleva un gorro navideño durante la temporada.
 */
const InstitutionalLogos: React.FC<InstitutionalLogosProps> = ({
  height = 72,
  className = '',
  variant = 'compact',
}) => {
  const theme = useTheme();
  const dark = theme.palette.mode === 'dark';
  const gap = variant === 'login' ? 2 : 1.25;
  const conGorro = variant === 'login' && esTemporadaNavidad();
  const ruleH = Math.round(height * 0.55);

  const icplSrc = publicAsset(dark ? 'synesis-logo-dark.svg' : 'synesis-logo.svg');
  // SVG nítido: CEHTA + CARDIOVASCULAR + corazón (sin subtítulo).
  const cehtaSrc = publicAsset(dark ? 'cehta-logo-dark.svg' : 'cehta-logo.svg');

  return (
    <Box
      className={`institutional-logos ${className}`}
      sx={{
        display: 'flex',
        flexDirection: 'row',
        alignItems: 'center',
        justifyContent: 'center',
        gap,
        width: '100%',
        minWidth: 0,
      }}
      aria-label="Instituciones: Pueblo de Luis y CEHTA"
    >
      <LogoInstitucional
        src={icplSrc}
        alt="Instituto de Cardiología Pueblo de Luis"
        height={height}
        maxWidth="46%"
        gorro={conGorro && <GorroNavidad viewBox="0 0 908 632" transform="translate(172 160) rotate(-24) scale(-2.2 2.2)" />}
      />
      <Box
        aria-hidden
        sx={{
          width: '1px',
          height: ruleH,
          flexShrink: 0,
          bgcolor: 'divider',
          opacity: 0.8,
        }}
      />
      <LogoInstitucional
        src={cehtaSrc}
        alt="CEHTA Cardiovascular"
        height={height * 0.92}
        maxWidth="50%"
        gorro={conGorro && <GorroNavidad viewBox="0 0 560 200" transform="translate(508 34) rotate(16) scale(0.9)" />}
      />
    </Box>
  );
};

export default InstitutionalLogos;
