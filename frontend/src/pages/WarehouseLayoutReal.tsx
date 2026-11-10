/**
 * Warehouse Layout - Real-time Interactive Map
 * Displays warehouse grid with gateway positions and forklift location
 * Shows RSSI signal strength for each gateway with dynamic room dimensions
 */

import { useState, useEffect, useRef } from 'react';
import { DashboardLayout } from '@/components/layout/DashboardLayout';
import { Skeleton } from '@/components/ui/skeleton';
import apiService, { api } from '@/services/api';

export default function WarehouseLayoutReal() {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [gateways, setGateways] = useState<any[]>([]);
  const [position, setPosition] = useState<any>(null);
  const [rssiData, setRssiData] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [autoRefresh, setAutoRefresh] = useState(true);
  const [refreshInterval, setRefreshInterval] = useState(2000);

  // Dynamic Room Geometry (defaults to 5m x 5m for Major Project physical setup)
  const [roomDimensions, setRoomDimensions] = useState({ width: 5.0, length: 5.0 });

  const CANVAS_WIDTH = 800;
  const CANVAS_HEIGHT = 800;

  // Fetch data
  const fetchData = async () => {
    try {
      const [gRes, pRes, rRes, roomRes] = await Promise.all([
        apiService.getGateways().catch(() => ({ gateways: [] })),
        apiService.getLatestPosition().catch(() => ({ position: null })),
        apiService.getRSSIHistory(100).catch(() => ({ readings: [] })),
        api.getRoomDimensions().catch(() => ({ width: 5.0, length: 5.0 })),
      ]);

      setGateways(gRes.gateways || []);
      setPosition(pRes.position);
      setRssiData(rRes.readings || []);
      if (roomRes && roomRes.width && roomRes.length) {
        setRoomDimensions({ width: roomRes.width, length: roomRes.length });
      }
    } catch (err) {
      console.error('Failed to fetch:', err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchData();
  }, []);

  useEffect(() => {
    if (!autoRefresh) return;
    const interval = setInterval(fetchData, refreshInterval);
    return () => clearInterval(interval);
  }, [autoRefresh, refreshInterval]);

  // Draw canvas
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const warehouseWidth = roomDimensions.width || 5.0;
    const warehouseHeight = roomDimensions.length || 5.0;

    // Clear canvas
    ctx.fillStyle = '#1e293b';
    ctx.fillRect(0, 0, CANVAS_WIDTH, CANVAS_HEIGHT);

    // Draw grid
    ctx.strokeStyle = '#334155';
    ctx.lineWidth = 1;
    const gridDivisions = 10;
    for (let i = 0; i <= gridDivisions; i++) {
      const x = (i / gridDivisions) * CANVAS_WIDTH;
      const y = (i / gridDivisions) * CANVAS_HEIGHT;
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x, CANVAS_HEIGHT);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(CANVAS_WIDTH, y);
      ctx.stroke();
    }

    // Draw border
    ctx.strokeStyle = '#60a5fa';
    ctx.lineWidth = 3;
    ctx.strokeRect(0, 0, CANVAS_WIDTH, CANVAS_HEIGHT);

    // Helper: Convert warehouse coords to canvas coords
    const toCanvasCoords = (x: number, y: number) => ({
      x: (x / warehouseWidth) * CANVAS_WIDTH,
      y: (y / warehouseHeight) * CANVAS_HEIGHT,
    });

    // Helper: Get RSSI for gateway
    const getLatestRSSI = (gId: string) => {
      const readings = rssiData.filter((r) => r.gateway_id === gId);
      return readings.length > 0 ? readings[readings.length - 1].rssi : null;
    };

    // Helper: Get color from RSSI
    const getRSSIColor = (rssi: number | null) => {
      if (!rssi) return '#666666';
      if (rssi > -50) return '#22c55e'; // Green
      if (rssi > -70) return '#3b82f6'; // Blue
      if (rssi > -85) return '#eab308'; // Yellow
      if (rssi > -100) return '#f97316'; // Orange
      return '#ef4444'; // Red
    };

    // Draw gateways
    gateways.forEach((gw) => {
      const loc = gw.location || (gw as any).position || { x: (gw as any).location_x ?? 0, y: (gw as any).location_y ?? 0 };
      const coords = toCanvasCoords(loc.x ?? 0, loc.y ?? 0);
      const rssi = getLatestRSSI(gw.gateway_id);
      const color = getRSSIColor(rssi);

      // Draw gateway circle
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.arc(coords.x, coords.y, 8, 0, Math.PI * 2);
      ctx.fill();

      // Draw signal rings
      ctx.strokeStyle = color;
      ctx.lineWidth = 2;
      ctx.globalAlpha = 0.3;
      for (let r = 1; r <= 3; r++) {
        ctx.beginPath();
        ctx.arc(coords.x, coords.y, 15 * r, 0, Math.PI * 2);
        ctx.stroke();
      }
      ctx.globalAlpha = 1.0;

      // Draw border
      ctx.strokeStyle = color;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(coords.x, coords.y, 8, 0, Math.PI * 2);
      ctx.stroke();

      // Draw label
      ctx.fillStyle = '#ffffff';
      ctx.font = 'bold 11px Arial';
      ctx.textAlign = 'center';
      ctx.fillText(gw.name, coords.x, coords.y - 20);

      // Draw RSSI value
      ctx.font = '10px Arial';
      ctx.fillStyle = color;
      ctx.fillText(`${rssi ? rssi + 'dBm' : '—'}`, coords.x, coords.y + 25);
    });

    // Draw forklift position
    if (position && position.x !== undefined && position.y !== undefined) {
      const coords = toCanvasCoords(position.x, position.y);

      // Confidence radius (uncertainty circle)
      if (position.accuracy) {
        const accuracyPixels = (position.accuracy / warehouseWidth) * CANVAS_WIDTH;
        ctx.fillStyle = 'rgba(59, 130, 246, 0.15)';
        ctx.beginPath();
        ctx.arc(coords.x, coords.y, accuracyPixels, 0, Math.PI * 2);
        ctx.fill();
        ctx.strokeStyle = 'rgba(59, 130, 246, 0.4)';
        ctx.lineWidth = 1;
        ctx.stroke();
      }

      // Forklift center icon
      ctx.fillStyle = '#a855f7';
      ctx.beginPath();
      ctx.arc(coords.x, coords.y, 12, 0, Math.PI * 2);
      ctx.fill();

      // Border
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(coords.x, coords.y, 12, 0, Math.PI * 2);
      ctx.stroke();

      // Crosshairs
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(coords.x - 16, coords.y);
      ctx.lineTo(coords.x + 16, coords.y);
      ctx.moveTo(coords.x, coords.y - 16);
      ctx.lineTo(coords.x, coords.y + 16);
      ctx.stroke();

      // Label
      ctx.fillStyle = '#ffffff';
      ctx.font = 'bold 12px Arial';
      ctx.textAlign = 'center';
      ctx.fillText(position.forklift_id || 'Forklift', coords.x, coords.y - 18);
    }
  }, [gateways, position, rssiData, roomDimensions]);

  return (
    <DashboardLayout>
      <div className="space-y-6">
        {/* Header */}
        <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4">
          <div>
            <h1 className="text-3xl font-bold text-foreground font-['Outfit']">Warehouse Layout Map</h1>
            <p className="text-muted-foreground text-sm">
              Real-time BLE anchor gateway layout & estimated forklift coordinates ({roomDimensions.width}m × {roomDimensions.length}m)
            </p>
          </div>
          <div className="flex gap-2">
            <button
              onClick={fetchData}
              className="px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded-lg text-sm font-medium transition"
            >
              🔄 Refresh
            </button>
            <button
              onClick={() => setAutoRefresh(!autoRefresh)}
              className={`px-4 py-2 rounded-lg text-white text-sm font-medium transition ${
                autoRefresh ? 'bg-green-600 hover:bg-green-700' : 'bg-gray-600 hover:bg-gray-700'
              }`}
            >
              {autoRefresh ? '⏸️ Auto' : '▶️ Auto'}
            </button>
          </div>
        </div>

        {/* Canvas or Skeleton Loader */}
        {loading ? (
          <div className="bg-card rounded-2xl p-6 border border-border shadow-lg space-y-4">
            <Skeleton className="w-full h-[600px] rounded-xl" />
          </div>
        ) : (
          <div className="bg-card rounded-2xl p-4 border border-border shadow-lg flex justify-center">
            <canvas
              ref={canvasRef}
              width={CANVAS_WIDTH}
              height={CANVAS_HEIGHT}
              className="max-w-full h-auto border-2 border-border/60 rounded-xl bg-slate-900"
            />
          </div>
        )}

        {/* Info Cards */}
        {loading ? (
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <Skeleton className="h-28 rounded-xl" />
            <Skeleton className="h-28 rounded-xl" />
            <Skeleton className="h-28 rounded-xl" />
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            {/* Gateways Info */}
            <div className="bg-card rounded-xl p-5 border border-border">
              <h3 className="text-sm font-semibold text-muted-foreground mb-1">📡 Active Gateways</h3>
              <div className="text-3xl font-bold text-blue-500">{gateways.length}</div>
              <div className="text-xs text-muted-foreground mt-2">
                {gateways.filter((g) => g.is_active).length} online and broadcasting
              </div>
            </div>

            {/* Position Info */}
            <div className="bg-card rounded-xl p-5 border border-border">
              <h3 className="text-sm font-semibold text-muted-foreground mb-1">📍 Forklift Position</h3>
              {position ? (
                <div>
                  <div className="text-sm text-foreground">
                    X: <span className="font-bold text-blue-400">{position.x.toFixed(2)}m</span> | Y:{' '}
                    <span className="font-bold text-emerald-400">{position.y.toFixed(2)}m</span>
                  </div>
                  <div className="text-xs text-muted-foreground mt-1">
                    Accuracy: ±{position.accuracy?.toFixed(2) || '0.50'}m | Confidence: {position.confidence || 85}%
                  </div>
                  {position.speed !== undefined && position.speed > 0.01 && (
                    <div className="text-xs text-teal-400 mt-1">
                      Speed: {(position.speed * 3.6).toFixed(1)} km/h
                    </div>
                  )}
                </div>
              ) : (
                <div className="text-muted-foreground text-sm">No position coordinates calculated yet</div>
              )}
            </div>

            {/* Status */}
            <div className="bg-card rounded-xl p-5 border border-border">
              <h3 className="text-sm font-semibold text-muted-foreground mb-1">⏱️ Telemetry Engine</h3>
              <div className="text-sm text-foreground">
                Auto-refresh: <span className={autoRefresh ? 'text-emerald-400 font-semibold' : 'text-muted-foreground'}>
                  {autoRefresh ? 'ACTIVE (2s)' : 'PAUSED'}
                </span>
              </div>
              <div className="text-xs text-muted-foreground mt-1">
                Room Boundary: {roomDimensions.width}m × {roomDimensions.length}m (Dynamic Scaling)
              </div>
            </div>
          </div>
        )}
      </div>
    </DashboardLayout>
  );
}
