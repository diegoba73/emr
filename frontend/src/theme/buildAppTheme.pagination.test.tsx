import React from 'react';
import { render, screen } from '@testing-library/react';
import { ThemeProvider } from '@mui/material/styles';
import TablePagination from '@mui/material/TablePagination';
import { buildAppTheme } from './buildAppTheme';

function Paginacion(props: Partial<React.ComponentProps<typeof TablePagination>>) {
  return (
    <table>
      <tfoot>
        <tr>
          <TablePagination count={0} page={0} rowsPerPage={10} onPageChange={() => {}} {...props} />
        </tr>
      </tfoot>
    </table>
  );
}

describe('buildAppTheme — TablePagination en español', () => {
  it('usa textos en español por defecto y respeta las props explícitas', () => {
    render(
      <ThemeProvider theme={buildAppTheme('light')}>
        <Paginacion />
        <Paginacion count={25} labelRowsPerPage="Por página" />
      </ThemeProvider>
    );
    expect(screen.getByText('Filas por página:')).toBeInTheDocument();
    expect(screen.getByText('0–0 de 0')).toBeInTheDocument();
    expect(screen.getByText('Por página')).toBeInTheDocument();
    expect(screen.getByText('1–10 de 25')).toBeInTheDocument();
    expect(screen.queryByText(/Rows per page/)).not.toBeInTheDocument();
    expect(screen.queryByText(/ of /)).not.toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: 'Ir a la página anterior' })).toHaveLength(2);
    expect(screen.getAllByRole('button', { name: 'Ir a la página siguiente' })).toHaveLength(2);
  });

  it('count desconocido (-1) se muestra como «más de»', () => {
    render(
      <ThemeProvider theme={buildAppTheme('dark')}>
        <Paginacion count={-1} />
      </ThemeProvider>
    );
    expect(screen.getByText('1–10 de más de 10')).toBeInTheDocument();
  });
});
