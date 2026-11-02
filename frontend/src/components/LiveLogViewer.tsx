// ==============================================================================
// File: src/components/LiveLogViewer.tsx
// Description: In-Dashboard Real-Time Log Viewer & Observability Terminal (Option A).
// Purpose: Fulfills Option A requirement. Streams live system events over WebSockets
//          into an interactive dark console. Provides severity filtering (DEBUG,
//          INFO, WARNING, ERROR), text search, auto-scroll lock, buffer clearing,
//          and full log file export without console.log spam.
// ==============================================================================

import React, { useState, useEffect, useRef, useMemo } from 'react';
import {
  Terminal,
  Search,
  Filter,
  Trash2,
  Download,
  ArrowDown,
  Pause,
  Play,
  CheckCircle2,
  AlertCircle,
  AlertTriangle,
  Info,
  RotateCcw,
} from 'lucide-react';
import { LogEntry } from '../types';
import { api } from '../services/api';
import { socketService } from '../services/socket';

interface SourceCategory {
  id: string;
  label: string;
  shortLabel: string;
  icon: string;
  description: string;
  matches: (mod: string) => boolean;
}

const SOURCE_CATEGORIES: SourceCategory[] = [
  {
    id: 'ALL',
    label: 'All Streams',
    shortLabel: 'All',
    icon: '⚡',
    description: 'All system and hardware log streams',
    matches: () => true,
  },
  {
    id: 'GATEWAY',
    label: 'BLE Gateway (RSSI & IMU)',
    shortLabel: '📡 Gateway / RSSI',
    icon: '📡',
    description: 'Android Phone BLE RSSI packets, Arduino Nano IMU readings, positioning',
    matches: (mod) => {
      const m = (mod || '').toLowerCase();
      return (
        m.includes('gateway') ||
        m.includes('positioning') ||
        m.includes('telemetryapi') ||
        m.includes('impact')
      );
    },
  },
  {
    id: 'CAMERA',
    label: 'ESP32 Camera & Vision AI',
    shortLabel: '📷 Camera / Vision',
    icon: '📷',
    description: 'ESP32-CAM MJPEG frames, YOLO detection, M/N-K load state machine',
    matches: (mod) => {
      const m = (mod || '').toLowerCase();
      return (
        m.includes('camera') ||
        m.includes('yolo') ||
        m.includes('vision') ||
        m.includes('operations')
      );
    },
  },
  {
    id: 'DHT',
    label: 'DHT Climate Telemetry',
    shortLabel: '🌡️ DHT Climate',
    icon: '🌡️',
    description: 'Raspberry Pi DHT11 ambient temperature and humidity metrics',
    matches: (mod) => {
      const m = (mod || '').toLowerCase();
      return m.includes('dht') || m.includes('environmental');
    },
  },
  {
    id: 'SAFETY',
    label: 'Safety & Geofences',
    shortLabel: '🚨 Safety Alerts',
    icon: '🚨',
    description: 'Zone incursion alarms, threshold excursions, critical impacts',
    matches: (mod) => {
      const m = (mod || '').toLowerCase();
      return m.includes('geofence') || m.includes('safety') || m.includes('impact');
    },
  },
  {
    id: 'SYSTEM',
    label: 'System Core',
    shortLabel: '⚙️ Core System',
    icon: '⚙️',
    description: 'Database WAL, WebSocket bus, bootstrapping, and server lifecycle',
    matches: (mod) => {
      const m = (mod || '').toLowerCase();
      return (
        m.includes('bootstrap') ||
        m.includes('database') ||
        m.includes('websocket') ||
        m.includes('shutdown') ||
        m.includes('logviewer') ||
        m.includes('system')
      );
    },
  },
];

export const LiveLogViewer: React.FC = () => {
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [levelFilter, setLevelFilter] = useState<string>('');
  const [sourceFilter, setSourceFilter] = useState<string>('ALL');
  const [specificModule, setSpecificModule] = useState<string>('');
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [autoScroll, setAutoScroll] = useState<boolean>(true);
  const [isPaused, setIsPaused] = useState<boolean>(false);
  const [totalInBuffer, setTotalInBuffer] = useState<number>(0);

  const consoleEndRef = useRef<HTMLDivElement | null>(null);

  // Initial fetch of in-memory logs
  useEffect(() => {
    const fetchInitial = async () => {
      try {
        const res = await api.getLogs('', '', 300);
        setLogs(res.logs || []);
        setTotalInBuffer(res.total_in_buffer || 0);
      } catch (e) {
        console.error('Failed to load initial logs:', e);
      }
    };
    fetchInitial();
  }, []);

  // Listen for real-time incoming log events over WebSocket
  useEffect(() => {
    const unsubscribe = socketService.onLogEvent((newEntry: LogEntry) => {
      if (isPaused) return;

      setLogs((prev) => {
        const next = [...prev, newEntry];
        if (next.length > 1000) {
          next.shift();
        }
        return next;
      });
      setTotalInBuffer((prev) => Math.min(1000, prev + 1));
    });

    return () => {
      unsubscribe();
    };
  }, [isPaused]);

  // Handle auto-scroll
  useEffect(() => {
    if (autoScroll && consoleEndRef.current) {
      consoleEndRef.current.scrollIntoView({ behavior: 'smooth' });
    }
  }, [logs, autoScroll]);

  const handleClear = async () => {
    try {
      await api.clearLogs();
      setLogs([]);
      setTotalInBuffer(0);
    } catch (e) {
      console.error('Failed to clear logs:', e);
    }
  };

  const handleDownload = () => {
    window.open('/api/logs/download', '_blank');
  };

  // Live count of logs per component category
  const sourceCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    SOURCE_CATEGORIES.forEach((cat) => {
      counts[cat.id] = logs.filter((l) => cat.matches(l.module || '')).length;
    });
    return counts;
  }, [logs]);

  // Distinct module tags present in current buffer
  const distinctModules = useMemo(() => {
    const set = new Set<string>();
    logs.forEach((l) => {
      if (l.module) set.add(l.module);
    });
    return Array.from(set).sort();
  }, [logs]);

  // Multi-dimensional filtering (Severity + Hardware Component + Module Tag + Search)
  const filteredLogs = useMemo(() => {
    return logs.filter((entry) => {
      // 1. Severity filter
      if (levelFilter && entry.level !== levelFilter) {
        return false;
      }

      // 2. Specific module dropdown filter
      if (specificModule && entry.module !== specificModule) {
        return false;
      }

      // 3. Source category filter
      const activeCat = SOURCE_CATEGORIES.find((c) => c.id === sourceFilter);
      if (activeCat && !activeCat.matches(entry.module || '')) {
        return false;
      }

      // 4. Free text search across message, module, and data
      if (searchQuery) {
        const q = searchQuery.toLowerCase();
        const msgMatch = (entry.message || '').toLowerCase().includes(q);
        const modMatch = (entry.module || '').toLowerCase().includes(q);
        const dataMatch = entry.data ? JSON.stringify(entry.data).toLowerCase().includes(q) : false;
        if (!msgMatch && !modMatch && !dataMatch) return false;
      }

      return true;
    });
  }, [logs, levelFilter, specificModule, sourceFilter, searchQuery]);

  const isAnyFilterActive =
    levelFilter !== '' || sourceFilter !== 'ALL' || specificModule !== '' || searchQuery !== '';

  const handleResetFilters = () => {
    setLevelFilter('');
    setSourceFilter('ALL');
    setSpecificModule('');
    setSearchQuery('');
  };

  return (
    <div className="glass-panel rounded-2xl p-5 border border-gray-800 flex flex-col gap-4 shadow-2xl h-[720px]">
      {/* Terminal Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 pb-4 border-b border-gray-800">
        <div className="flex items-center gap-3">
          <div className="h-10 w-10 rounded-xl bg-purple-600/20 border border-purple-500/30 flex items-center justify-center text-purple-400">
            <Terminal className="h-5 w-5" />
          </div>
          <div>
            <h2 className="font-['Outfit'] font-bold text-lg text-white flex items-center gap-2">
              In-Dashboard Live Log Viewer
              <span className="text-[10px] font-mono px-2 py-0.5 rounded-full bg-emerald-500/20 text-emerald-400 font-semibold">
                Option A Live Stream
              </span>
            </h2>
            <p className="text-xs text-gray-400">
              Buffered memory stream: <span className="font-mono text-gray-300 font-semibold">{totalInBuffer}</span> entries in RAM
              {filteredLogs.length !== logs.length && (
                <span className="text-purple-300 ml-1.5 font-medium">
                  • Showing {filteredLogs.length} matching
                </span>
              )}
            </p>
          </div>
        </div>

        {/* Toolbar Controls */}
        <div className="flex flex-wrap items-center gap-2">
          {/* Pause / Resume Button */}
          <button
            onClick={() => setIsPaused(!isPaused)}
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium border transition-colors ${
              isPaused
                ? 'bg-amber-500/20 border-amber-500/40 text-amber-300'
                : 'bg-gray-800 border-gray-700 text-gray-300 hover:text-white'
            }`}
          >
            {isPaused ? <Play className="h-3.5 w-3.5" /> : <Pause className="h-3.5 w-3.5" />}
            {isPaused ? 'Resume Stream' : 'Pause Stream'}
          </button>

          {/* Auto Scroll Toggle */}
          <button
            onClick={() => setAutoScroll(!autoScroll)}
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium border transition-colors ${
              autoScroll
                ? 'bg-blue-600/20 border-blue-500/40 text-blue-300'
                : 'bg-gray-800 border-gray-700 text-gray-400 hover:text-white'
            }`}
          >
            <ArrowDown className="h-3.5 w-3.5" />
            Auto-Scroll: {autoScroll ? 'ON' : 'OFF'}
          </button>

          {/* Export Disk Log */}
          <button
            onClick={handleDownload}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-gray-800 border border-gray-700 text-gray-300 text-xs font-medium hover:text-white hover:bg-gray-700 transition-colors"
            title="Download full system.log file"
          >
            <Download className="h-3.5 w-3.5" />
            Download Log
          </button>

          {/* Clear Buffer */}
          <button
            onClick={handleClear}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-400 text-xs font-medium hover:bg-rose-500/20 transition-colors"
          >
            <Trash2 className="h-3.5 w-3.5" />
            Clear
          </button>
        </div>
      </div>

      {/* Component / Telemetry Source Category Filter Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 p-2 bg-gray-900/70 rounded-xl border border-gray-800">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-[11px] font-semibold text-gray-400 uppercase tracking-wider flex items-center gap-1 shrink-0 mr-1">
            <Filter className="h-3 w-3 text-purple-400" />
            Stream:
          </span>
          {SOURCE_CATEGORIES.map((cat) => {
            const isSelected = sourceFilter === cat.id && !specificModule;
            const count = sourceCounts[cat.id] || 0;
            return (
              <button
                key={cat.id}
                onClick={() => {
                  setSourceFilter(cat.id);
                  setSpecificModule('');
                }}
                title={cat.description}
                className={`flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-medium border transition-all ${
                  isSelected
                    ? 'bg-purple-600/30 border-purple-500/70 text-white shadow-md shadow-purple-950/40'
                    : 'bg-gray-800/60 border-gray-700/60 text-gray-400 hover:text-gray-200 hover:bg-gray-800'
                }`}
              >
                <span>{cat.icon}</span>
                <span>{cat.shortLabel}</span>
                <span
                  className={`text-[10px] px-1.5 py-0.2 rounded-full font-mono font-semibold ${
                    isSelected ? 'bg-purple-500/40 text-purple-200' : 'bg-gray-800 text-gray-400'
                  }`}
                >
                  {count}
                </span>
              </button>
            );
          })}
        </div>

        {/* Specific module tag dropdown & reset button */}
        <div className="flex items-center gap-2 ml-auto">
          {distinctModules.length > 0 && (
            <select
              value={specificModule}
              onChange={(e) => {
                setSpecificModule(e.target.value);
                if (e.target.value) setSourceFilter('ALL');
              }}
              className="bg-gray-800 border border-gray-700 rounded-lg px-2.5 py-1 text-xs text-gray-300 focus:outline-none focus:border-purple-500 transition-colors"
            >
              <option value="">Specific Tag: All ({distinctModules.length})</option>
              {distinctModules.map((m) => (
                <option key={m} value={m}>
                  [{m}]
                </option>
              ))}
            </select>
          )}

          {isAnyFilterActive && (
            <button
              onClick={handleResetFilters}
              className="flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] text-gray-400 hover:text-rose-300 bg-gray-800/80 hover:bg-rose-500/10 border border-gray-700 hover:border-rose-500/30 transition-colors"
              title="Reset all filters"
            >
              <RotateCcw className="h-3 w-3" />
              Reset
            </button>
          )}
        </div>
      </div>

      {/* Filter & Search Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        {/* Search */}
        <div className="relative flex-1 min-w-[260px]">
          <Search className="absolute left-3 top-2.5 h-4 w-4 text-gray-500" />
          <input
            type="text"
            placeholder="Search log messages, module tags, or payload JSON..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full bg-gray-900 border border-gray-700 rounded-xl pl-9 pr-4 py-2 text-xs text-white placeholder-gray-500 focus:outline-none focus:border-blue-500 transition-colors"
          />
        </div>

        {/* Severity Level Filter Buttons */}
        <div className="flex items-center gap-1.5 bg-gray-900/80 p-1 rounded-xl border border-gray-800 text-xs">
          <span className="text-[10px] font-semibold text-gray-400 uppercase tracking-wider px-1">
            Severity:
          </span>
          {[
            { label: 'ALL', value: '' },
            { label: 'DEBUG', value: 'DEBUG' },
            { label: 'INFO', value: 'INFO' },
            { label: 'WARNING', value: 'WARNING' },
            { label: 'ERROR', value: 'ERROR' },
          ].map((lvl) => (
            <button
              key={lvl.label}
              onClick={() => setLevelFilter(lvl.value)}
              className={`px-3 py-1 rounded-lg font-mono text-[11px] font-semibold transition-all ${
                levelFilter === lvl.value
                  ? 'bg-blue-600 text-white shadow'
                  : 'text-gray-400 hover:text-white hover:bg-gray-800'
              }`}
            >
              {lvl.label}
            </button>
          ))}
        </div>
      </div>

      {/* Terminal Output Console */}
      <div className="flex-1 bg-black/90 rounded-xl border border-gray-800/90 p-4 font-mono text-xs overflow-y-auto space-y-1.5 selection:bg-purple-900/50">
        {filteredLogs.length > 0 ? (
          filteredLogs.map((log, index) => {
            const timeStr = log.timestamp
              ? (log.timestamp.includes(':') && !log.timestamp.includes('T')
                  ? log.timestamp
                  : isNaN(Date.parse(log.timestamp))
                  ? log.timestamp
                  : new Date(log.timestamp).toLocaleTimeString())
              : '--:--:--';

            return (
              <div
                key={index}
                className="flex items-start gap-2.5 leading-relaxed hover:bg-white/[0.03] px-2 py-0.5 rounded transition-colors group"
              >
                {/* Timestamp */}
                <span className="text-gray-500 text-[11px] select-none shrink-0 font-mono">
                  [{timeStr}]
                </span>

                {/* Level Tag Badge */}
                <span
                  className={`px-1.5 py-0.2 rounded text-[10px] font-bold shrink-0 uppercase tracking-wider ${
                    log.level === 'ERROR'
                      ? 'bg-rose-500/20 text-rose-400 border border-rose-500/30'
                      : log.level === 'WARNING'
                      ? 'bg-amber-500/20 text-amber-400 border border-amber-500/30'
                      : log.level === 'DEBUG'
                      ? 'bg-gray-700/40 text-gray-400 border border-gray-700'
                      : 'bg-blue-500/20 text-blue-400 border border-blue-500/30'
                  }`}
                >
                  {log.level}
                </span>

                {/* Module Scope */}
                <span className="text-purple-400 font-semibold shrink-0">
                  [{log.module}]
                </span>

                {/* Message */}
                <span
                  className={`flex-1 break-all ${
                    log.level === 'ERROR'
                      ? 'text-rose-300 font-medium'
                      : log.level === 'WARNING'
                      ? 'text-amber-200'
                      : 'text-gray-200'
                  }`}
                >
                  {log.message}
                </span>

                {/* Attached metadata preview */}
                {log.data && Object.keys(log.data).length > 0 && (
                  <span className="text-gray-500 text-[10px] shrink-0 font-mono opacity-60 group-hover:opacity-100 transition-opacity">
                    {JSON.stringify(log.data)}
                  </span>
                )}
              </div>
            );
          })
        ) : (
          <div className="flex flex-col items-center justify-center h-full text-gray-500">
            <Terminal className="h-8 w-8 mb-2 text-gray-600" />
            <p>No log records match the current filter.</p>
          </div>
        )}
        <div ref={consoleEndRef} />
      </div>
    </div>
  );
};
