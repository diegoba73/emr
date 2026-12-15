import React from 'react';
import { render, screen } from '@testing-library/react';
import QrAnuncioImprimible from './QrAnuncioImprimible';
import { getKioscoConfig } from '../services/recepcionApi';
import { resolveKioscoPublicOrigin } from '../utils/kioscoPublicOrigin';

jest.mock('../services/recepcionApi', () => ({ getKioscoConfig: jest.fn() }));
jest.mock('../utils/kioscoPublicOrigin', () => ({
  buildKioscoAnuncioUrl: (o: string) => (o ? `${o.replace(/\/$/, '')}/kiosco-recepcion` : ''),
  getStoredKioscoPublicOrigin: () => '',
  resolveKioscoPublicOrigin: jest.fn(() => ''),
  setStoredKioscoPublicOrigin: jest.fn(),
}));
jest.mock('../components/recepcion/QrCodeImage', () => (p: { value: string; size?: number }) => (
  <img alt="Código QR" data-size={p.size} src={`qr:${p.value}`} />
));

/** Reglas CSS emitidas por emotion (jsdom no hace layout). */
function reglas(): string {
  return Array.from(document.styleSheets)
    .flatMap((s) => Array.from(s.cssRules).map((r) => r.cssText))
    .join('\n');
}

/** Declaraciones del breakpoint xs (MUI las emite en `@media (min-width:0px)`). */
function reglaXs(el: Element): string {
  const cls = Array.from(el.classList).find((c) => /^css-/.test(c))!;
  const re = new RegExp(`@media \\(min-width:\\s*0px\\)\\s*\\{\\s*\\.${cls.replace(/-/g, '\\-')}\\s*\\{[^}]*\\}`, 'g');
  return (reglas().match(re) || []).join('\n');
}

beforeEach(() => {
  (resolveKioscoPublicOrigin as jest.Mock).mockReturnValue('');
});

describe('QrAnuncioImprimible — teléfono', () => {
  it('sin origen: alerta con la variable envolvente y campo de host adaptable', async () => {
    (getKioscoConfig as jest.Mock).mockResolvedValue({});
    render(<QrAnuncioImprimible />);
    const alerta = screen.getByText(/No hay origen configurado/).closest('.MuiAlert-root')!;
    expect(alerta).toHaveTextContent('PUBLIC_API_BASE_URL=https://emr.icpueblodeluis.com.ar:8080');
    const campo = screen.getByLabelText('URL o host').closest('.MuiTextField-root')!;
    // Base (xs): sin mínimo de 280 px y ancho completo.
    expect(reglaXs(campo)).toMatch(/min-width:\s*0/);
    expect(reglaXs(campo)).toMatch(/(^|[{;\s])width:\s*100%/);
    expect(reglas()).toMatch(/\.MuiAlert-message\s*\{[^}]*overflow-wrap:\s*anywhere/);
    expect(screen.getByText('Sin URL todavía')).toBeInTheDocument();
  });

  it('con origen: el QR conserva 280 px y el papel reduce solo el padding en xs', async () => {
    (resolveKioscoPublicOrigin as jest.Mock).mockReturnValue('https://ejemplo.test');
    (getKioscoConfig as jest.Mock).mockResolvedValue({});
    render(<QrAnuncioImprimible />);
    const qr = await screen.findByAltText('Código QR');
    expect(qr).toHaveAttribute('data-size', '280');
    expect(screen.getByText('https://ejemplo.test/kiosco-recepcion')).toBeInTheDocument();
    expect(screen.getByLabelText('Override (opcional)')).toBeInTheDocument();
    const papel = screen.getByTestId('qr-anuncio-papel');
    expect(reglaXs(papel)).toMatch(/padding:\s*16px/);
    // Impresión y desde sm conservan p: 4 (32 px).
    expect(reglas()).toMatch(/@media print\s*\{[^}]*padding:\s*32px/);
  });
});
