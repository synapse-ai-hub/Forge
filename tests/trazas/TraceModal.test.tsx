import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { TraceModal } from '../components/TraceModal';

// Mock dependencies
jest.mock('../components/TraceFilters', () => ({
  __esModule: true,
  default: ({ onFilterChange, currentFilters }) => (
    <div data-testid="trace-filters">
      <button onClick={() => onFilterChange({ sessionId: 'test-id', creatorId: 'test-creator', runId: 'test-run' })}>Apply Filters</button>
      <div data-testid="filters-current">{JSON.stringify(currentFilters)}</div>
    </div>
  ),
}));

import TraceFilters from '../components/TraceFilters';

// Mock the TraceViewer component to prevent complex rendering during unit tests
jest.mock('../components/TraceViewer', () => ({
  __esModule: true,
  default: ({ nodes, edges, onNodeClick }) => (
    <div data-testid="trace-viewer">
      Graph Loaded (Nodes: {nodes?.length || 0})
    </div>
  ),
}));

// Mock the API fetch call
global.fetch = jest.fn();

describe('TraceModal Component', () => {
  const mockOnClose = jest.fn();
  const mockFetch = global.fetch as jest.Mock;

  beforeEach(() => {
    jest.clearAllMocks();
  });

  it('should render correctly when closed and handle close button click', () => {
    render(<TraceModal onClose={mockOnClose} />);
    expect(screen.getByText('Análisis de Trazas de Agentes')).toBeInTheDocument();
    const closeButton = screen.getByRole('button', { name: /Cerrar/i });
    fireEvent.click(closeButton);
    expect(mockOnClose).toHaveBeenCalledTimes(1);
  });

  it('should display loading state while fetching data', async () => {
    mockFetch.mockImplementation(() => Promise.resolve({
      ok: true,
      json: () => Promise.resolve({ status: 'success', data: null }),
    }));
    render(<TraceModal onClose={mockOnClose} />);
    expect(screen.getByText('Cargando grafo de trazas...')).toBeInTheDocument();
  });

  it('should display graph data when fetch is successful', async () => {
    mockFetch.mockImplementation(() => Promise.resolve({
      ok: true,
      json: () => Promise.resolve({ status: 'success', data: { nodes: [{ id: 'n1' }], edges: [] } }),
    }));
    render(<TraceModal onClose={mockOnClose} />);
    await waitFor(() => {
      expect(screen.getByTestId('trace-viewer')).toBeInTheDocument();
      expect(screen.getByText('Graph Loaded (Nodes: 1)')).toBeInTheDocument();
    });
  });

  it('should display error message when fetch fails', async () => {
    mockFetch.mockImplementation(() => Promise.resolve({
      ok: false,
      status: 500,
      json: () => Promise.resolve({ message: 'Server Error' }),
    }));
    render(<TraceModal onClose={mockOnClose} />);
    await waitFor(() => {
      expect(screen.getByText('Error: HTTP error! Status: 500')).toBeInTheDocument();
    });
  });

  it('should refetch data when filters change', async () => {
    mockFetch.mockImplementation(() => Promise.resolve({
      ok: true,
      json: () => Promise.resolve({ status: 'success', data: { nodes: [{ id: 'n1' }], edges: [] } }),
    }));
    const mockOnFilterChange = jest.fn();
    render(<TraceModal onClose={mockOnClose} />);
    
    // Initial load check
    expect(global.fetch).toHaveBeenCalledTimes(1);

    // Simulate filter change
    const filtersContainer = screen.getByTestId('trace-filters');
    fireEvent.click(filtersContainer.querySelector('button'));

    await waitFor(() => {
      // Check that a new fetch was triggered after filter change
      expect(global.fetch).toHaveBeenCalledTimes(2);
    });
  });
});