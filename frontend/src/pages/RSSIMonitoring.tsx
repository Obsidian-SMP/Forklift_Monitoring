/**
 * RSSI Monitoring & Dashboard Page
 * Real-time BLE RSSI data with position tracking and warehouse layout
 * Displays live RSSI readings, gateway status, and calculated forklift positions
 */

import { useState, useEffect } from 'react';
import { DashboardLayout } from '@/components/layout/DashboardLayout';
import { GatewaySignalComponent } from '@/components/dashboard/GatewaySignalComponent';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Badge } from '@/components/ui/badge';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { AlertCircle, Wifi, MapPin, Zap, Activity, Plus, RefreshCw, Trash2, Pencil, X } from 'lucide-react';
import apiService from '@/services/api';
import type { GatewayCalibration } from '@/services/api';
import { usePositioningActivation } from '@/hooks/usePositioningActivation';
import { io } from 'socket.io-client';

interface CalibrationSample {
  distance_m: number;
  rssi_dbm: number;
  reading_count: number;
}

// Convert UTC timestamp to Indian Standard Time (IST - UTC+5:30)
function convertToIST(timestamp: string | number | Date): string {
  try {
    const date = new Date(timestamp);
    if (isNaN(date.getTime())) {
      return 'Invalid Time';
    }
    // Add 5:30 hours for IST
    const istDate = new Date(date.getTime() + (5.5 * 60 * 60 * 1000));
    return istDate.toLocaleString('en-IN', { 
      timeZone: 'Asia/Kolkata',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hour12: false
    });
  } catch (e) {
    return 'Invalid Time';
  }
}

function getTimestampMs(timestamp: string): number {
  const utcTimestamp = /(?:Z|[+-]\d{2}:\d{2})$/i.test(timestamp)
    ? timestamp
    : `${timestamp}Z`;
  return Date.parse(utcTimestamp);
}

export default function RSSIMonitoring() {
  usePositioningActivation();

  const [gateways, setGateways] = useState<any[]>([]);
  const [rssiHistory, setRSSIHistory] = useState<any[]>([]);
  const [position, setPosition] = useState<any>(null);
  const [latestRawRSSI, setLatestRawRSSI] = useState<Record<string, any>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [refreshInterval, setRefreshInterval] = useState(2000);
  const [autoRefresh, setAutoRefresh] = useState(true);

  // Gateway management state
  const [gatewayFormData, setGatewayFormData] = useState({
    name: '',
    location_x: 0,
    location_y: 0,
    location_z: 0,
  });
  const [editingGatewayId, setEditingGatewayId] = useState<string | null>(null);
  const [isEditModalOpen, setIsEditModalOpen] = useState(false);
  const [editModalData, setEditModalData] = useState({ name: '', location_x: 0, location_y: 0, location_z: 0 });
  const [gatewaySubmitting, setGatewaySubmitting] = useState(false);
  const [gatewaySuccess, setGatewaySuccess] = useState<string | null>(null);
  const [gatewayError, setGatewayError] = useState<string | null>(null);
  const [calibrationGatewayId, setCalibrationGatewayId] = useState('');
  const [calibrationDistance, setCalibrationDistance] = useState('');
  const [calibrationSamples, setCalibrationSamples] = useState<CalibrationSample[]>([]);
  const [savedCalibration, setSavedCalibration] = useState<GatewayCalibration | null>(null);
  const [calibrationBusy, setCalibrationBusy] = useState(false);
  const [calibrationMessage, setCalibrationMessage] = useState<string | null>(null);
  const [calibrationError, setCalibrationError] = useState<string | null>(null);

  // Fetch all monitoring data
  const fetchData = async () => {
    try {
      setError(null);

      // Fetch in parallel
      const results = await Promise.allSettled([
        apiService.getGateways(),
        apiService.getRSSIHistory(50),
        apiService.getLatestPosition(),
      ]);

      const [gatewaysRes, historyRes, positionRes] = results;

      if (gatewaysRes.status === 'fulfilled') {
        const gatewayList = gatewaysRes.value.gateways || [];
        setGateways(gatewayList);
        setCalibrationGatewayId((current) => current || gatewayList[0]?.gateway_id || '');
      }
      if (historyRes.status === 'fulfilled') {
        setRSSIHistory(historyRes.value.readings || []);
      }
      if (positionRes.status === 'fulfilled') {
        setPosition(positionRes.value.position);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to fetch data');
      console.error('RSSI fetch error:', err);
    } finally {
      setLoading(false);
    }
  };

  // Initial fetch
  useEffect(() => {
    fetchData();
  }, []);

  useEffect(() => {
    if (!calibrationGatewayId) {
      setSavedCalibration(null);
      return;
    }

    let cancelled = false;
    setCalibrationError(null);
    apiService.getGatewayCalibration(calibrationGatewayId)
      .then((response) => {
        if (!cancelled) setSavedCalibration(response.calibration);
      })
      .catch((err) => {
        if (!cancelled) {
          setCalibrationError(err instanceof Error ? err.message : 'Failed to load calibration');
        }
      });

    return () => {
      cancelled = true;
    };
  }, [calibrationGatewayId]);

  // Receive the exact RSSI value accepted by the backend without waiting for polling.
  useEffect(() => {
    const apiUrl = import.meta.env.VITE_API_URL || 'http://localhost:5000/api';
    const socketUrl = apiUrl.replace(/\/api\/?$/, '');
    const socket = io(socketUrl, {
      transports: ['websocket', 'polling'],
    });

    socket.on('rssi_update', (payload: { reading?: any }) => {
      const reading = payload?.reading;
      if (!reading?.gateway_id) return;

      setLatestRawRSSI((current) => ({
        ...current,
        [reading.gateway_id]: reading,
      }));
      setRSSIHistory((current) => [
        reading,
        ...current.filter((item) => item.id !== reading.id),
      ].slice(0, 100));
      setGateways((current) => current.map((gateway) =>
        gateway.gateway_id === reading.gateway_id
          ? { ...gateway, last_seen: reading.timestamp, is_active: true }
          : gateway
      ));
    });

    return () => {
      socket.disconnect();
    };
  }, []);

  // Auto-refresh
  useEffect(() => {
    if (!autoRefresh) return;
    const interval = setInterval(fetchData, refreshInterval);
    return () => clearInterval(interval);
  }, [refreshInterval, autoRefresh]);

  // Get latest RSSI for each gateway
  const getLatestRSSI = (gatewayId: string): number | null => {
    const liveReading = latestRawRSSI[gatewayId];
    if (liveReading) return liveReading.rssi;

    const readings = rssiHistory.filter((r) => r.gateway_id === gatewayId);
    return readings.length > 0 ? readings[0].rssi : null;
  };

  const handleCaptureCalibrationSample = () => {
    const distance = Number(calibrationDistance);
    if (!calibrationGatewayId || !Number.isFinite(distance) || distance <= 0) {
      setCalibrationError('Select a gateway and enter a valid known distance.');
      return;
    }

    const cutoff = Date.now() - 10000;
    const recentValues = rssiHistory
      .filter((reading) => reading.gateway_id === calibrationGatewayId)
      .filter((reading) => {
        const timestamp = getTimestampMs(reading.timestamp);
        return Number.isFinite(timestamp) && timestamp >= cutoff && timestamp <= Date.now();
      })
      .map((reading) => Number(reading.rssi))
      .filter((rssi) => Number.isFinite(rssi) && rssi >= -120 && rssi <= 0)
      .sort((a, b) => a - b);

    if (recentValues.length < 3) {
      setCalibrationError('Need at least 3 fresh readings from this gateway. Wait for live RSSI data, then capture again.');
      return;
    }

    const middle = Math.floor(recentValues.length / 2);
    const median = recentValues.length % 2
      ? recentValues[middle]
      : (recentValues[middle - 1] + recentValues[middle]) / 2;

    setCalibrationSamples((current) => [
      ...current,
      {
        distance_m: distance,
        rssi_dbm: Number(median.toFixed(1)),
        reading_count: recentValues.length,
      },
    ]);
    setCalibrationError(null);
    setCalibrationMessage(`Captured ${recentValues.length} recent readings at ${distance} m (median ${median.toFixed(1)} dBm).`);
  };

  const handleSaveCalibration = async () => {
    const distinctDistances = new Set(calibrationSamples.map((sample) => sample.distance_m));
    if (calibrationSamples.length < 3 || distinctDistances.size < 3) {
      setCalibrationError('Capture samples at 3 or more distinct known distances before fitting.');
      return;
    }

    try {
      setCalibrationBusy(true);
      setCalibrationError(null);
      setCalibrationMessage(null);
      const response = await apiService.saveGatewayCalibration(
        calibrationGatewayId,
        calibrationSamples.map(({ distance_m, rssi_dbm }) => ({ distance_m, rssi_dbm }))
      );
      setSavedCalibration(response.calibration);
      setCalibrationMessage(
        `Calibration saved. Fit error: ${response.calibration.rmse.toFixed(2)} dB. Positioning will use the new values.`
      );
    } catch (err) {
      setCalibrationError(err instanceof Error ? err.message : 'Failed to save calibration');
    } finally {
      setCalibrationBusy(false);
    }
  };

  // Get RSSI signal strength indicator
  const getSignalStatus = (rssi: number | null) => {
    if (!rssi)
      return { color: 'gray', label: 'No Signal', percent: 0, bg: 'bg-gray-600' };
    if (rssi > -50)
      return { color: 'green', label: 'Excellent', percent: 100, bg: 'bg-green-600' };
    if (rssi > -70)
      return { color: 'blue', label: 'Good', percent: 75, bg: 'bg-blue-600' };
    if (rssi > -85)
      return { color: 'yellow', label: 'Fair', percent: 50, bg: 'bg-yellow-600' };
    if (rssi > -100)
      return { color: 'orange', label: 'Weak', percent: 25, bg: 'bg-orange-600' };
    return { color: 'red', label: 'Very Weak', percent: 10, bg: 'bg-red-600' };
  };

  // Gateway management handlers
  const handleAddGateway = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!gatewayFormData.name.trim()) {
      setGatewayError('Gateway name is required');
      return;
    }

    // Check if gateway with same name already exists
    const isDuplicate = gateways.some(
      (gw) => gw.name.toLowerCase() === gatewayFormData.name.toLowerCase()
    );

    if (isDuplicate) {
      setGatewayError(`⚠️ Gateway "${gatewayFormData.name}" already exists!`);
      return;
    }

    try {
      setGatewaySubmitting(true);
      setGatewayError(null);
      await apiService.addOrUpdateGateway(
        gatewayFormData.name,
        gatewayFormData.location_x,
        gatewayFormData.location_y,
        gatewayFormData.location_z
      );
      setGatewaySuccess(`Gateway "${gatewayFormData.name}" saved successfully!`);
      setGatewayFormData({ name: '', location_x: 0, location_y: 0, location_z: 0 });
      setTimeout(() => setGatewaySuccess(null), 3000);
      // Refresh gateways list
      fetchData();
    } catch (err) {
      const errorMsg = err instanceof Error ? err.message : 'Failed to save gateway';
      setGatewayError(errorMsg);
    } finally {
      setGatewaySubmitting(false);
    }
  };

  // Edit gateway handler
  const handleEditGateway = (gateway: any) => {
    setEditingGatewayId(gateway.gateway_id);
    setEditModalData({
      name: gateway.name,
      location_x: gateway.location.x,
      location_y: gateway.location.y,
      location_z: gateway.location.z,
    });
    setIsEditModalOpen(true);
  };

  // Update gateway position from modal
  const handleUpdateGatewayPosition = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingGatewayId) return;

    try {
      setGatewaySubmitting(true);
      setGatewayError(null);
      await apiService.addOrUpdateGateway(
        editModalData.name,
        editModalData.location_x,
        editModalData.location_y,
        editModalData.location_z
      );
      setGatewaySuccess(`Gateway "${editModalData.name}" updated successfully!`);
      setTimeout(() => setGatewaySuccess(null), 3000);
      setIsEditModalOpen(false);
      setEditingGatewayId(null);
      fetchData();
    } catch (err) {
      const errorMsg = err instanceof Error ? err.message : 'Failed to update gateway';
      setGatewayError(errorMsg);
    } finally {
      setGatewaySubmitting(false);
    }
  };

  // Delete gateway handler
  const handleDeleteGateway = async (gatewayId: string, gatewayName: string) => {
    if (!confirm(`Are you sure you want to delete gateway "${gatewayName}"?`)) {
      return;
    }

    try {
      await apiService.deleteGateway(gatewayId);
      setGatewaySuccess(`Gateway "${gatewayName}" deleted successfully!`);
      setTimeout(() => setGatewaySuccess(null), 3000);
      fetchData();
    } catch (err) {
      setGatewayError(err instanceof Error ? err.message : 'Failed to delete gateway');
    }
  };

  if (loading && gateways.length === 0) {
    return (
      <DashboardLayout>
        <div className="flex items-center justify-center h-96">
          <div className="text-center">
            <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-blue-500 mx-auto mb-4"></div>
            <p className="text-muted-foreground">Loading RSSI data...</p>
          </div>
        </div>
      </DashboardLayout>
    );
  }

  return (
    <DashboardLayout>
      <div className="max-w-7xl mx-auto space-y-6">
        {/* Header */}
        <div className="flex items-center justify-between mb-8">
          <div>
            <h1 className="text-3xl font-bold text-gray-900 dark:text-white mb-2">
              📡 BLE Gateway & Position Monitor
            </h1>
            <p className="text-gray-600 dark:text-gray-300">
              Real-time RSSI readings with trilateration positioning
            </p>
          </div>
          <div className="flex gap-2">
            <button
              onClick={() => {
                const elem = document.getElementById('gateway-management');
                elem?.scrollIntoView({ behavior: 'smooth' });
              }}
              className="px-4 py-2 bg-purple-600 hover:bg-purple-700 dark:bg-purple-500 dark:hover:bg-purple-600 text-white rounded-lg transition flex items-center gap-2"
            >
              ⚙️ Manage Gateways
            </button>
            <button
              onClick={fetchData}
              className="px-4 py-2 bg-blue-600 hover:bg-blue-700 dark:bg-blue-500 dark:hover:bg-blue-600 text-white rounded-lg transition"
            >
              🔄 Refresh
            </button>
            <button
              onClick={() => setAutoRefresh(!autoRefresh)}
              className={`px-4 py-2 rounded-lg transition ${
                autoRefresh
                  ? 'bg-green-600 hover:bg-green-700 dark:bg-green-500 dark:hover:bg-green-600'
                  : 'bg-muted hover:bg-muted/80'
              } text-white`}
            >
              {autoRefresh ? '⏸️' : '▶️'} Auto
            </button>
          </div>
        </div>

        {error && (
          <div className="p-4 bg-red-500/20 border border-red-500 rounded-lg mb-6 text-red-300">
            ⚠️ {error}
          </div>
        )}

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 mb-8">
          {/* Gateway Status Cards */}
          {gateways.map((gateway) => {
            const rssi = getLatestRSSI(gateway.gateway_id);
            const status = getSignalStatus(rssi);

            return (
              <div
                key={gateway.gateway_id}
                className="bg-card border border-border rounded-lg p-6 shadow-lg hover:shadow-xl transition"
              >
                {/* Header */}
                <div className="flex items-center justify-between mb-4">
                  <div>
                    <h3 className="text-xl font-bold text-foreground">{gateway.name}</h3>
                    <p className="text-xs text-muted-foreground">{gateway.gateway_id}</p>
                  </div>
                  <div className="flex items-center gap-2">
                    <div
                      className={`w-4 h-4 rounded-full ${
                        gateway.is_active ? 'bg-green-500' : 'bg-muted'
                      }`}
                    ></div>
                    <button
                      onClick={() => handleEditGateway(gateway)}
                      className="p-2 hover:bg-blue-500/20 rounded transition text-blue-500 dark:text-blue-400 hover:text-blue-600 dark:hover:text-blue-300"
                      title="Edit gateway"
                    >
                      <Pencil className="w-4 h-4" />
                    </button>
                    <button
                      onClick={() => handleDeleteGateway(gateway.gateway_id, gateway.name)}
                      className="p-2 hover:bg-red-500/20 rounded transition text-red-500 dark:text-red-400 hover:text-red-600 dark:hover:text-red-300"
                      title="Delete gateway"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                </div>

                {/* RSSI Value */}
                <div className="mb-4">
                  <div className="text-3xl font-bold text-foreground mb-1">
                    {rssi ? `${rssi} dBm` : '—'}
                  </div>
                  <div
                    className={`text-sm font-semibold ${
                      status.color === 'green'
                        ? 'text-green-600 dark:text-green-400'
                        : status.color === 'blue'
                        ? 'text-blue-600 dark:text-blue-400'
                        : status.color === 'yellow'
                        ? 'text-yellow-600 dark:text-yellow-400'
                        : status.color === 'orange'
                        ? 'text-orange-600 dark:text-orange-400'
                        : status.color === 'red'
                        ? 'text-red-600 dark:text-red-400'
                        : 'text-muted-foreground'
                    }`}
                  >
                    {status.label}
                  </div>
                </div>

                {/* Signal Strength Bar */}
                <div className="mb-4">
                  <div className="w-full bg-muted rounded-full h-2 overflow-hidden">
                    <div
                      className={`h-full ${status.bg}`}
                      style={{ width: `${status.percent}%` }}
                    ></div>
                  </div>
                </div>

                {/* Position */}
                <div className="text-sm text-foreground space-y-1">
                  <div>
                    <span className="text-muted-foreground">Position:</span> (
                    {gateway.location.x.toFixed(1)}, {gateway.location.y.toFixed(1)})m
                  </div>
                  {gateway.last_seen && (
                    <div>
                      <span className="text-muted-foreground">Last seen:</span>{' '}
                      {convertToIST(gateway.last_seen)}
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </div>

        {/* Position & Forklift Info */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 mb-8">
          {/* Calculated Position */}
          {position && (
            <div className="bg-card border border-border rounded-lg p-6 shadow-lg">
              <h2 className="text-2xl font-bold text-foreground mb-4">📍 Calculated Position</h2>
              <div className="grid grid-cols-3 gap-4 mb-4">
                <div>
                  <div className="text-3xl font-bold text-blue-600 dark:text-blue-400">
                    {position.x.toFixed(2)}m
                  </div>
                  <div className="text-sm text-muted-foreground">X Coordinate</div>
                </div>
                <div>
                  <div className="text-3xl font-bold text-green-600 dark:text-green-400">
                    {position.y.toFixed(2)}m
                  </div>
                  <div className="text-sm text-muted-foreground">Y Coordinate</div>
                </div>
                <div>
                  <div className="text-3xl font-bold text-purple-600 dark:text-purple-400">
                    {position.z.toFixed(2)}m
                  </div>
                  <div className="text-sm text-muted-foreground">Z Height</div>
                </div>
              </div>
              {position.accuracy && (
                <div className="p-3 bg-muted rounded">
                  <div className="text-amber-600 dark:text-amber-400 font-semibold">
                    Accuracy: ±{position.accuracy.toFixed(2)}m
                  </div>
                  <div className="text-xs text-muted-foreground mt-1">
                    Based on trilateration of {gateways.length} gateways
                  </div>
                </div>
              )}
              {position.timestamp && (
                <div className="text-xs text-muted-foreground mt-3">
                  Updated: {convertToIST(position.timestamp)}
                </div>
              )}
            </div>
          )}
        </div>

        {/* Per-gateway RSSI calibration */}
        <section className="bg-card border border-border rounded-lg p-6 shadow-lg mb-8">
          <div className="mb-5">
            <h2 className="text-2xl font-bold text-foreground">📐 RSSI Calibration</h2>
            <p className="text-sm text-muted-foreground mt-1">
              Place the forklift beacon at measured distances from one gateway, capture live RSSI samples, then fit and save that gateway's distance model.
            </p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mb-4">
            <div>
              <label className="block text-sm font-medium text-foreground mb-1">Gateway</label>
              <select
                value={calibrationGatewayId}
                onChange={(event) => {
                  setCalibrationGatewayId(event.target.value);
                  setCalibrationSamples([]);
                  setCalibrationMessage(null);
                  setCalibrationError(null);
                }}
                className="w-full px-3 py-2 bg-background text-foreground rounded-lg border border-border"
                disabled={calibrationBusy}
              >
                {gateways.map((gateway) => (
                  <option key={gateway.gateway_id} value={gateway.gateway_id}>
                    {gateway.name} ({gateway.gateway_id})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-sm font-medium text-foreground mb-1">Known distance from gateway (m)</label>
              <div className="flex gap-2">
                <input
                  type="number"
                  min="0.1"
                  max="100"
                  step="0.1"
                  value={calibrationDistance}
                  onChange={(event) => setCalibrationDistance(event.target.value)}
                  placeholder="e.g. 2.0"
                  className="min-w-0 flex-1 px-3 py-2 bg-background text-foreground rounded-lg border border-border"
                  disabled={calibrationBusy}
                />
                <button
                  type="button"
                  onClick={handleCaptureCalibrationSample}
                  disabled={calibrationBusy || !calibrationGatewayId}
                  className="px-4 py-2 bg-blue-600 hover:bg-blue-700 disabled:bg-muted text-white rounded-lg font-medium"
                >
                  Capture sample
                </button>
              </div>
            </div>
          </div>

          <p className="text-xs text-muted-foreground mb-4">
            Keep the beacon still at each measured distance and capture at least 3 distinct distances. Each capture uses the median of at least 3 live readings from the last 10 seconds. Keep gateway height and beacon orientation consistent.
          </p>

          {calibrationError && (
            <div className="p-3 bg-red-500/10 border border-red-500/30 rounded-lg mb-3 text-red-600 dark:text-red-400 text-sm">
              {calibrationError}
            </div>
          )}
          {calibrationMessage && (
            <div className="p-3 bg-green-500/10 border border-green-500/30 rounded-lg mb-3 text-green-700 dark:text-green-400 text-sm">
              {calibrationMessage}
            </div>
          )}

          {savedCalibration && (
            <div className="p-3 bg-muted/50 rounded-lg mb-4 text-sm text-foreground">
              Active saved values: P₀ {savedCalibration.tx_power.toFixed(2)} dBm, path-loss n {savedCalibration.path_loss_n.toFixed(3)}, fit RMSE {savedCalibration.rmse.toFixed(2)} dB ({savedCalibration.sample_count} samples).
            </div>
          )}
          {!savedCalibration && calibrationGatewayId && !calibrationError && (
            <div className="text-sm text-muted-foreground mb-4">No saved calibration for this gateway; backend defaults are currently used.</div>
          )}

          {calibrationSamples.length > 0 && (
            <div className="overflow-x-auto mb-4">
              <table className="w-full text-sm">
                <thead className="border-b border-border text-muted-foreground">
                  <tr>
                    <th className="text-left py-2 px-3">Known distance</th>
                    <th className="text-left py-2 px-3">Median RSSI</th>
                    <th className="text-left py-2 px-3">Readings</th>
                    <th className="text-right py-2 px-3">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {calibrationSamples.map((sample, index) => (
                    <tr key={`${sample.distance_m}-${index}`} className="border-b border-border">
                      <td className="py-2 px-3">{sample.distance_m.toFixed(2)} m</td>
                      <td className="py-2 px-3">{sample.rssi_dbm.toFixed(1)} dBm</td>
                      <td className="py-2 px-3">{sample.reading_count}</td>
                      <td className="py-2 px-3 text-right">
                        <button
                          type="button"
                          onClick={() => setCalibrationSamples((current) => current.filter((_, rowIndex) => rowIndex !== index))}
                          className="text-red-600 dark:text-red-400 hover:underline"
                          disabled={calibrationBusy}
                        >
                          Remove
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <button
            type="button"
            onClick={handleSaveCalibration}
            disabled={calibrationBusy || calibrationSamples.length < 3 || new Set(calibrationSamples.map((sample) => sample.distance_m)).size < 3}
            className="px-4 py-2 bg-green-600 hover:bg-green-700 disabled:bg-muted disabled:text-muted-foreground text-white rounded-lg font-medium"
          >
            {calibrationBusy ? 'Fitting and saving...' : 'Fit and apply calibration'}
          </button>
        </section>

        {/* RSSI History */}
        <div className="bg-card border border-border rounded-lg p-6 shadow-lg">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-2xl font-bold text-foreground">📊 RSSI History</h2>
            <select
              value={refreshInterval}
              onChange={(e) => setRefreshInterval(Number(e.target.value))}
              className="px-3 py-1 bg-muted text-foreground rounded text-sm border border-border focus:outline-none focus:ring-2 focus:ring-blue-500"
            >
              <option value={1000}>1s</option>
              <option value={2000}>2s</option>
              <option value={5000}>5s</option>
            </select>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="border-b border-border">
                <tr className="text-muted-foreground">
                  <th className="text-left py-2 px-3">Gateway</th>
                  <th className="text-left py-2 px-3">RSSI (dBm)</th>
                  <th className="text-left py-2 px-3">Signal</th>
                  <th className="text-left py-2 px-3">Forklift</th>
                  <th className="text-left py-2 px-3">Timestamp</th>
                </tr>
              </thead>
              <tbody className="text-foreground">
                {rssiHistory.slice(0, 20).map((reading, idx) => {
                  const status = getSignalStatus(reading.rssi);
                  return (
                    <tr key={idx} className="border-b border-border hover:bg-muted/50">
                      <td className="py-2 px-3 font-mono text-sm">
                        {reading.gateway_id}
                      </td>
                      <td className="py-2 px-3 font-bold">{reading.rssi}</td>
                      <td className="py-2 px-3">
                        <span
                          className={`px-2 py-1 rounded text-xs font-semibold text-white ${status.bg}`}
                        >
                          {status.label}
                        </span>
                      </td>
                      <td className="py-2 px-3 text-muted-foreground">
                        {reading.forklift_id}
                      </td>
                      <td className="py-2 px-3 text-xs text-muted-foreground">
                        {convertToIST(reading.timestamp)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="text-xs text-muted-foreground mt-2">
            Showing latest 20 readings • Total: {rssiHistory.length}
          </div>
        </div>

        {/* Gateway Management Section */}
        <div id="gateway-management" className="grid grid-cols-1 lg:grid-cols-2 gap-6 mt-12">
          {/* Add/Update Gateway Form */}
          <div className="bg-card border border-border rounded-lg p-6 shadow-lg">
            <h2 className="text-2xl font-bold text-foreground mb-6 flex items-center gap-2">
              <Plus className="w-6 h-6" /> Add Gateway
            </h2>

            {gatewayError && (
              <div className="p-3 bg-red-500/10 border border-red-500/30 rounded-lg mb-4 text-red-600 dark:text-red-400 text-sm">
                ⚠️ {gatewayError}
              </div>
            )}
            {gatewaySuccess && (
              <div className="p-3 bg-green-500/10 border border-green-500/30 rounded-lg mb-4 text-green-600 dark:text-green-400 text-sm">
                ✅ {gatewaySuccess}
              </div>
            )}

            <form onSubmit={handleAddGateway} className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-foreground mb-1">
                  Gateway Name *
                </label>
                <input
                  type="text"
                  placeholder="e.g., office_phone, warehouse_tablet"
                  value={gatewayFormData.name}
                  onChange={(e) =>
                    setGatewayFormData({ ...gatewayFormData, name: e.target.value })
                  }
                  className="w-full px-3 py-2 bg-background text-foreground rounded-lg border border-border focus:border-blue-500 focus:ring-2 focus:ring-blue-500/20 outline-none"
                  disabled={gatewaySubmitting}
                />
              </div>

              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="block text-xs font-medium text-foreground mb-1">
                    X Position (m) *
                  </label>
                  <input
                    type="number"
                    step="0.1"
                    placeholder="0"
                    value={gatewayFormData.location_x}
                    onChange={(e) =>
                      setGatewayFormData({ ...gatewayFormData, location_x: parseFloat(e.target.value) || 0 })
                    }
                    className="w-full px-3 py-2 bg-background text-foreground rounded-lg border border-border focus:border-blue-500 focus:ring-2 focus:ring-blue-500/20 outline-none"
                    disabled={gatewaySubmitting}
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-foreground mb-1">
                    Y Position (m) *
                  </label>
                  <input
                    type="number"
                    step="0.1"
                    placeholder="0"
                    value={gatewayFormData.location_y}
                    onChange={(e) =>
                      setGatewayFormData({ ...gatewayFormData, location_y: parseFloat(e.target.value) || 0 })
                    }
                    className="w-full px-3 py-2 bg-background text-foreground rounded-lg border border-border focus:border-blue-500 focus:ring-2 focus:ring-blue-500/20 outline-none"
                    disabled={gatewaySubmitting}
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-foreground mb-1">
                    Z Position (m)
                  </label>
                  <input
                    type="number"
                    step="0.1"
                    placeholder="0"
                    value={gatewayFormData.location_z}
                    onChange={(e) =>
                      setGatewayFormData({ ...gatewayFormData, location_z: parseFloat(e.target.value) || 0 })
                    }
                    className="w-full px-3 py-2 bg-background text-foreground rounded-lg border border-border focus:border-blue-500 focus:ring-2 focus:ring-blue-500/20 outline-none"
                    disabled={gatewaySubmitting}
                  />
                </div>
              </div>

              <button
                type="submit"
                disabled={gatewaySubmitting || !gatewayFormData.name.trim()}
                className="w-full px-4 py-2 bg-blue-600 hover:bg-blue-700 dark:bg-blue-500 dark:hover:bg-blue-600 disabled:bg-muted disabled:text-muted-foreground text-white rounded-lg font-medium transition"
              >
                {gatewaySubmitting ? 'Saving...' : '💾 Save Gateway'}
              </button>
            </form>

            <div className="mt-6 p-4 bg-muted/50 rounded-lg text-xs text-muted-foreground">
              <p className="font-semibold mb-2 text-foreground">💡 How to use:</p>
              <ul className="list-disc list-inside space-y-1">
                <li>Enter a unique gateway name (e.g., office_phone)</li>
                <li>Set X, Y coordinates (required for trilateration)</li>
                <li>Set Z height (optional, default 0)</li>
                <li>To edit a gateway's position, click the edit icon on its card</li>
              </ul>
            </div>
          </div>

          {/* Configured Gateways List */}
          <div className="bg-card border border-border rounded-lg p-6 shadow-lg">
            <div className="flex items-center justify-between mb-6">
              <h2 className="text-2xl font-bold text-foreground flex items-center gap-2">
                <Wifi className="w-6 h-6" /> Configured Gateways
              </h2>
              <Badge variant="outline" className="bg-muted text-foreground border-border">
                {gateways.length} gateway(s)
              </Badge>
            </div>

            {gateways.length === 0 ? (
              <div className="text-center py-8 text-muted-foreground">
                <Wifi className="w-12 h-12 mx-auto mb-3 opacity-50" />
                <p>No gateways configured yet</p>
                <p className="text-xs mt-2">Add one using the form on the left</p>
              </div>
            ) : (
              <div className="space-y-3 max-h-96 overflow-y-auto">
                {gateways.map((gateway) => (
                  <div key={gateway.gateway_id} className="bg-muted/50 rounded-lg p-4">
                    <div className="flex items-center justify-between mb-3">
                      <div>
                        <h3 className="font-semibold text-foreground">{gateway.name}</h3>
                        <p className="text-xs text-muted-foreground">{gateway.gateway_id}</p>
                      </div>
                      <Badge
                        className={`${
                          gateway.is_active
                            ? 'bg-green-500/20 text-green-600 dark:text-green-400 border-green-500/30'
                            : 'bg-muted text-muted-foreground border-border'
                        }`}
                      >
                        {gateway.is_active ? '✓ Active' : 'Inactive'}
                      </Badge>
                    </div>

                    <div className="grid grid-cols-3 gap-2 text-sm mb-2">
                      <div className="flex items-center gap-1">
                        <MapPin className="w-3 h-3 text-blue-500 dark:text-blue-400" />
                        <span className="text-muted-foreground">
                          X: <span className="font-mono text-blue-600 dark:text-blue-400">{gateway.location.x.toFixed(2)}m</span>
                        </span>
                      </div>
                      <div className="flex items-center gap-1">
                        <MapPin className="w-3 h-3 text-green-500 dark:text-green-400" />
                        <span className="text-muted-foreground">
                          Y: <span className="font-mono text-green-600 dark:text-green-400">{gateway.location.y.toFixed(2)}m</span>
                        </span>
                      </div>
                      <div className="flex items-center gap-1">
                        <MapPin className="w-3 h-3 text-purple-500 dark:text-purple-400" />
                        <span className="text-muted-foreground">
                          Z: <span className="font-mono text-purple-600 dark:text-purple-400">{gateway.location.z.toFixed(2)}m</span>
                        </span>
                      </div>
                    </div>

                    {gateway.last_seen && (
                      <div className="text-xs text-muted-foreground">
                        Last seen: {convertToIST(gateway.last_seen)}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Edit Gateway Position Modal */}
      <Dialog open={isEditModalOpen} onOpenChange={setIsEditModalOpen}>
        <DialogContent className="sm:max-w-[425px]">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Pencil className="w-5 h-5" />
              Edit Gateway Position
            </DialogTitle>
            <DialogDescription>
              Update the position coordinates for <strong>{editModalData.name}</strong>
            </DialogDescription>
          </DialogHeader>

          <form onSubmit={handleUpdateGatewayPosition} className="space-y-4">
            <div className="grid grid-cols-3 gap-4">
              <div>
                <label className="block text-sm font-medium text-foreground mb-2">
                  X Position (m)
                </label>
                <input
                  type="number"
                  step="0.1"
                  value={editModalData.location_x}
                  onChange={(e) =>
                    setEditModalData({ ...editModalData, location_x: parseFloat(e.target.value) || 0 })
                  }
                  className="w-full px-3 py-2 bg-background text-foreground rounded-lg border border-border focus:border-blue-500 focus:ring-2 focus:ring-blue-500/20 outline-none"
                  disabled={gatewaySubmitting}
                  required
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-foreground mb-2">
                  Y Position (m)
                </label>
                <input
                  type="number"
                  step="0.1"
                  value={editModalData.location_y}
                  onChange={(e) =>
                    setEditModalData({ ...editModalData, location_y: parseFloat(e.target.value) || 0 })
                  }
                  className="w-full px-3 py-2 bg-background text-foreground rounded-lg border border-border focus:border-blue-500 focus:ring-2 focus:ring-blue-500/20 outline-none"
                  disabled={gatewaySubmitting}
                  required
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-foreground mb-2">
                  Z Position (m)
                </label>
                <input
                  type="number"
                  step="0.1"
                  value={editModalData.location_z}
                  onChange={(e) =>
                    setEditModalData({ ...editModalData, location_z: parseFloat(e.target.value) || 0 })
                  }
                  className="w-full px-3 py-2 bg-background text-foreground rounded-lg border border-border focus:border-blue-500 focus:ring-2 focus:ring-blue-500/20 outline-none"
                  disabled={gatewaySubmitting}
                  required
                />
              </div>
            </div>

            {gatewayError && (
              <div className="p-3 bg-red-500/10 border border-red-500/30 rounded-lg text-red-600 dark:text-red-400 text-sm">
                ⚠️ {gatewayError}
              </div>
            )}

            <DialogFooter>
              <button
                type="button"
                onClick={() => {
                  setIsEditModalOpen(false);
                  setEditingGatewayId(null);
                  setGatewayError(null);
                }}
                className="px-4 py-2 bg-muted hover:bg-muted/80 text-foreground rounded-lg font-medium transition"
                disabled={gatewaySubmitting}
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={gatewaySubmitting}
                className="px-4 py-2 bg-blue-600 hover:bg-blue-700 dark:bg-blue-500 dark:hover:bg-blue-600 disabled:bg-muted disabled:text-muted-foreground text-white rounded-lg font-medium transition"
              >
                {gatewaySubmitting ? 'Updating...' : '✓ Update Position'}
              </button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </DashboardLayout>
  );
}
