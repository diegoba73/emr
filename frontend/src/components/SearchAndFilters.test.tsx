import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import SearchAndFilters from './SearchAndFilters';

describe('SearchAndFilters', () => {
  it('expone búsqueda, Actualizar y alta con nombres accesibles', () => {
    const onRefresh = jest.fn();
    const onAdd = jest.fn();
    const onSearchChange = jest.fn();
    render(
      <SearchAndFilters
        searchTerm=""
        onSearchChange={onSearchChange}
        searchPlaceholder="Buscar por nombre, apellido o DNI..."
        onRefresh={onRefresh}
        onAdd={onAdd}
        addButtonText="Nuevo Paciente"
        totalItems={30}
        filteredItems={25}
      />,
    );
    fireEvent.change(screen.getByLabelText('Buscar'), { target: { value: '301' } });
    expect(onSearchChange).toHaveBeenCalledWith('301');
    fireEvent.click(screen.getByRole('button', { name: 'Actualizar' }));
    expect(onRefresh).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: 'Nuevo Paciente' }));
    expect(onAdd).toHaveBeenCalledTimes(1);
    expect(screen.getByText('Mostrando 25 de 30 elementos')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Limpiar todos los filtros' })).not.toBeInTheDocument();
  });

  it('sin permiso de alta no muestra el botón y con búsqueda activa permite limpiar', () => {
    const onSearchChange = jest.fn();
    const onFiltro = jest.fn();
    render(
      <SearchAndFilters
        searchTerm="ana"
        onSearchChange={onSearchChange}
        filters={{ medico: { value: 'x', label: 'Médico', options: [], onChange: onFiltro } }}
        totalItems={3}
        filteredItems={1}
      />,
    );
    expect(screen.queryByRole('button', { name: /Nuevo/ })).not.toBeInTheDocument();
    expect(screen.getByText('Filtros activos')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Limpiar todos los filtros' }));
    expect(onSearchChange).toHaveBeenCalledWith('');
    expect(onFiltro).toHaveBeenCalledWith('');
  });
});
