import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { avisar, ConfirmDialogHost, confirmar } from './ConfirmDialog';

const pedir = (fn: () => Promise<unknown>) => {
  const fin = jest.fn();
  act(() => {
    void fn().then(fin);
  });
  return fin;
};

describe('ConfirmDialog', () => {
  it('resuelve true solo al confirmar y usa las etiquetas pedidas', async () => {
    render(<ConfirmDialogHost />);
    const fin = pedir(() => confirmar('¿Seguimos?', { confirmarLabel: 'Validar', cancelarLabel: 'Revisar' }));
    expect(screen.getByRole('dialog')).toHaveTextContent('¿Seguimos?');
    expect(screen.getByRole('button', { name: 'Revisar' })).toBeInTheDocument();
    expect(fin).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Validar' }));
    await waitFor(() => expect(fin).toHaveBeenCalledWith(true));
  });

  it('Cancelar y Escape dan false; el clic afuera no responde', async () => {
    render(<ConfirmDialogHost />);
    const uno = pedir(() => confirmar('Uno'));
    fireEvent.click(document.querySelector('.MuiDialog-container')!);
    expect(uno).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }));
    await waitFor(() => expect(uno).toHaveBeenCalledWith(false));

    const dos = pedir(() => confirmar('Dos'));
    fireEvent.keyDown(await screen.findByRole('dialog'), { key: 'Escape' });
    await waitFor(() => expect(dos).toHaveBeenCalledWith(false));
  });

  it('en acciones destructivas el foco inicial queda en Cancelar', () => {
    render(<ConfirmDialogHost />);
    pedir(() => confirmar('¿Eliminar?', { peligro: true, confirmarLabel: 'Eliminar' }));
    expect(screen.getByRole('button', { name: 'Cancelar' })).toHaveFocus();
  });

  it('atiende pedidos simultáneos de a uno y avisar tiene un solo botón', async () => {
    render(<ConfirmDialogHost />);
    const a = pedir(() => confirmar('Primero'));
    const b = pedir(() => avisar('Segundo'));
    expect(screen.getByRole('dialog')).toHaveTextContent('Primero');
    fireEvent.click(screen.getByRole('button', { name: 'Confirmar' }));
    await waitFor(() => expect(a).toHaveBeenCalledWith(true));
    expect(b).not.toHaveBeenCalled();
    expect(screen.queryByRole('button', { name: 'Cancelar' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Entendido' }));
    await waitFor(() => expect(b).toHaveBeenCalled());
  });

  it('si el host se desmonta no queda confirmado', async () => {
    const { unmount } = render(<ConfirmDialogHost />);
    const fin = pedir(() => confirmar('¿Seguimos?'));
    unmount();
    await waitFor(() => expect(fin).toHaveBeenCalledWith(false));
  });
});
