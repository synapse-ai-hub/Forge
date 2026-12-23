import React, { useState, useCallback, useEffect, useRef } from 'react';
import { sessionService } from '../services/sessionService';

export interface FilterState {
  sessionId: string | null;
  creatorId: string | null;
  runId: string | null;
}

interface TraceFiltersProps {
  onFilterChange: (filters: FilterState) => void;
  currentFilters: FilterState;
}

interface ComboOption {
  value: string;
  label: string;
  group?: string;
}

interface ComboBoxProps {
  id: string;
  placeholder: string;
  options: ComboOption[];
  value: string | null;
  onSelect: (value: string | null) => void;
}

const FilterableDropdown: React.FC<ComboBoxProps> = ({ id, placeholder, options, value, onSelect }) => {
  const selected = options.find((o) => o.value === value) || null;
  const [text, setText] = useState<string>(selected ? selected.label : '');
  const [open, setOpen] = useState<boolean>(false);
  const boxRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setText(selected ? selected.label : '');
  }, [value, options.length]);

  useEffect(() => {
    // Close only on a complete click outside (press AND release
    // outside). A press held/dragged from inside (e.g. selecting
    // text) must never close the dropdown.
    let downOutside = false;
    const onDocMouseDown = (e: MouseEvent) => {
      downOutside = !!boxRef.current && !boxRef.current.contains(e.target as Node);
    };
    const onDocMouseUp = (e: MouseEvent) => {
      if (downOutside && boxRef.current && !boxRef.current.contains(e.target as Node)) {
        setOpen(false);
        setText(selected ? selected.label : '');
      }
      downOutside = false;
    };
    document.addEventListener('mousedown', onDocMouseDown);
    document.addEventListener('mouseup', onDocMouseUp);
    return () => {
      document.removeEventListener('mousedown', onDocMouseDown);
      document.removeEventListener('mouseup', onDocMouseUp);
    };
  }, [selected]);

  const q = text.trim().toLowerCase();
  const filtered = q
    ? options.filter((o) => o.label.toLowerCase().includes(q))
    : options;

  let lastGroup = '';
  return (
    <div ref={boxRef} className="relative">
      <input
        id={id}
        type="text"
        autoComplete="off"
        placeholder={placeholder}
        className="border rounded px-2 py-1.5 bg-white text-xs w-full"
        value={text}
        onChange={(e) => {
          setText(e.target.value);
          setOpen(true);
          if (e.target.value === '') {
            onSelect(null);
          }
        }}
        onMouseDown={() => {
          // Clear the text whenever the closed box is clicked so the
          // full list shows and the user can type to filter without
          // deleting the previous selection manually. While open
          // (user is typing), clicks must not wipe what they typed.
          // If they leave without choosing, the selected label is restored.
          if (!open) {
            setText('');
          }
        }}
        onFocus={() => setOpen(true)}
        onClick={() => setOpen(true)}
      />
      {open && (
        <ul className="absolute z-20 left-0 right-0 mt-1 max-h-56 overflow-auto border rounded bg-white shadow text-xs">
          {filtered.length === 0 && (
            <li className="px-2 py-1.5 text-gray-500">Sin resultados</li>
          )}
          {filtered.map((o) => {
            const showGroup = o.group && o.group !== lastGroup;
            lastGroup = o.group || lastGroup;
            return (
              <React.Fragment key={o.value}>
                {showGroup && (
                  <li className="px-2 pt-1.5 pb-0.5 text-gray-500 font-semibold">{o.group}</li>
                )}
                <li
                  className={`px-2 py-1.5 cursor-pointer hover:bg-blue-100 ${o.value === value ? 'bg-blue-50 font-semibold' : ''}`}
                  onMouseDown={(e) => {
                    e.preventDefault();
                    onSelect(o.value);
                    setText(o.label);
                    setOpen(false);
                  }}
                >
                  {o.label}
                </li>
              </React.Fragment>
            );
          })}
        </ul>
      )}
    </div>
  );
};

const TraceFilters: React.FC<TraceFiltersProps> = ({ onFilterChange, currentFilters }) => {
  const [activeTab, setActiveTab] = useState<'sessions' | 'creators' | 'runs'>('sessions');
  const [localFilters, setLocalFilters] = useState<FilterState>(currentFilters);
  const [sessions, setSessions] = useState<Array<any>>([]);
  const [creatorsByKind, setCreatorsByKind] = useState<Record<string, Array<any>>>({
    agent: [],
    skill: [],
    tool: [],
    workflow: []
  });
  const [runs, setRuns] = useState<Array<any>>([]);

  useEffect(() => {
    sessionService.listSessions()
      .then((data) => {
        if (Array.isArray(data)) {
          setSessions(data);
        }
      })
      .catch((err) => console.error("Error fetching sessions for trace filter:", err));

    // Fetch creators for all kinds: agent, skill, tool, workflow
    ['agent', 'skill', 'tool', 'workflow'].forEach(kind => {
      fetch(`/api/create/history?kind=${kind}`)
        .then(res => res.json())
        .then(data => {
          if (data.status === 'success' && Array.isArray(data.conversations)) {
            setCreatorsByKind(prev => ({
              ...prev,
              [kind]: data.conversations
            }));
          }
        })
        .catch(err => console.error(`Error fetching creators for kind ${kind}:`, err));
    });

    // Fetch workflow runs
    fetch('/api/metrics/workflow-runs/list')
      .then(res => res.json())
      .then(data => {
        if (data.status === 'success' && data.data && Array.isArray(data.data.runs)) {
          setRuns(data.data.runs);
        }
      })
      .catch(err => console.error("Error fetching workflow runs for trace filter:", err));
  }, []);

  const handleTabChange = useCallback((tab: 'sessions' | 'creators' | 'runs') => {
    setActiveTab(tab);
    if (tab === 'sessions') {
      setLocalFilters({ sessionId: localFilters.sessionId, creatorId: null, runId: null });
    } else if (tab === 'creators') {
      setLocalFilters({ sessionId: null, creatorId: localFilters.creatorId, runId: null });
    } else {
      setLocalFilters({ sessionId: null, creatorId: null, runId: localFilters.runId });
    }
  }, [localFilters]);

  const handleSelect = useCallback((name: 'sessionId' | 'creatorId' | 'runId', value: string | null) => {
    const updated = {
      sessionId: name === 'sessionId' ? value : null,
      creatorId: name === 'creatorId' ? value : null,
      runId: name === 'runId' ? value : null,
    };
    setLocalFilters(updated);
    onFilterChange(updated);
  }, [onFilterChange]);

  const sessionOptions: ComboOption[] = sessions.map((s) => ({
    value: s.session_id,
    label: s.title ? `${s.title} (ID: ${s.session_id})` : s.preview ? `${s.preview} (ID: ${s.session_id})` : `Sesión (ID: ${s.session_id})`,
  }));

  const creatorOptions: ComboOption[] = [];
  Object.entries(creatorsByKind).forEach(([kind, list]) => {
    if (!Array.isArray(list)) return;
    list.forEach((c: any) => {
      let raw = c.item_name || '';
      if (!raw || /Datos del formulario|Descripci|Mensaje del usuario|\n/.test(raw) || raw.length > 60) {
        const fm = c.first_message || c.item_name || '';
        const m = fm.match(/Nombre:\s*([^\n\-]+)/i);
        if (m && m[1]) {
          raw = m[1].trim();
        } else if (c.item_name && c.item_name.length <= 60 && !/Datos del formulario/.test(c.item_name)) {
          raw = c.item_name;
        } else {
          raw = (c.item_name || '').split('\n')[0].split('-')[0].trim() || 'sin-nombre';
        }
      }
      const shortName = raw.replace(/\(ID:.*?\)/g, '').trim().split('\n')[0].substring(0, 80);
      creatorOptions.push({
        value: c.creator_id,
        label: `${shortName} (ID: ${c.creator_id})`,
        group: `Tipo: ${kind.toUpperCase()}`,
      });
    });
  });

  const runOptions: ComboOption[] = runs.map((r) => {
    const dt = r.started_at ? String(r.started_at).replace('T', ' ').substring(0, 16) : 'sin fecha';
    return {
      value: r.run_id,
      label: r.workflow_name ? `${r.workflow_name} - ${dt} (Run ID: ${r.run_id})` : `${dt} (Run ID: ${r.run_id})`,
    };
  });

  return (
    <div className="trace-filters-container flex flex-col gap-3 p-2">
      <h3 className="filter-title font-semibold text-sm">Filtrar Trazas por Categoría</h3>
      
      {/* Tabs */}
      <div className="flex border-b text-xs font-medium">
        <button
          onClick={() => handleTabChange('sessions')}
          className={`flex-1 py-1.5 text-center border-b-2 ${activeTab === 'sessions' ? 'border-blue-600 text-blue-600 font-bold' : 'border-transparent text-gray-600'}`}
        >
          Sesiones
        </button>
        <button
          onClick={() => handleTabChange('creators')}
          className={`flex-1 py-1.5 text-center border-b-2 ${activeTab === 'creators' ? 'border-blue-600 text-blue-600 font-bold' : 'border-transparent text-gray-600'}`}
        >
          Creadores
        </button>
        <button
          onClick={() => handleTabChange('runs')}
          className={`flex-1 py-1.5 text-center border-b-2 ${activeTab === 'runs' ? 'border-blue-600 text-blue-600 font-bold' : 'border-transparent text-gray-600'}`}
        >
          Workflows
        </button>
      </div>

      {/* Tab Content */}
      <div className="flex flex-col gap-2 pt-2">
        {activeTab === 'sessions' && (
          <div className="flex flex-col gap-1 text-xs">
            <label htmlFor="sessionId">Seleccionar Sesión:</label>
            <FilterableDropdown
              id="sessionId"
              placeholder="Elija una sesión para verificar su traza — escriba para filtrar"
              options={sessionOptions}
              value={localFilters.sessionId}
              onSelect={(v) => handleSelect('sessionId', v)}
            />
          </div>
        )}

        {activeTab === 'creators' && (
          <div className="flex flex-col gap-1 text-xs">
            <label htmlFor="creatorId">Seleccionar Creador (por Tipo):</label>
            <FilterableDropdown
              id="creatorId"
              placeholder="Elija un creador — escriba para filtrar"
              options={creatorOptions}
              value={localFilters.creatorId}
              onSelect={(v) => handleSelect('creatorId', v)}
            />
          </div>
        )}

        {activeTab === 'runs' && (
          <div className="flex flex-col gap-1 text-xs">
            <label htmlFor="runId">Seleccionar Workflow:</label>
            <FilterableDropdown
              id="runId"
              placeholder="Elija un workflow — escriba para filtrar"
              options={runOptions}
              value={localFilters.runId}
              onSelect={(v) => handleSelect('runId', v)}
            />
          </div>
        )}
      </div>
    </div>
  );
};

export default TraceFilters;
