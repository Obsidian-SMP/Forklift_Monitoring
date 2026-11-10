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
import { AlertCircle, Wifi, MapPin, Zap, Activity, Plus, RefreshCw, Trash2, Pencil, X, Sliders, Radio, Target, CheckCircle2 } from 'lucide-react';
import apiService from '@/services/api';
import { Skeleton } from '@/components/ui/skeleton';
import { io } from 'socket.io-client';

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

export default function RSSIMonitoring() {
  const [gateways, setGateways] = useState<any[]>([]);
  const [rssiHistory, setRSSIHistory] = useState<any[]>([]);
  const [position, setPosition] = useState<any>(null);
  const [roomDimensions, setRoomDimensions] = useState<{ width: number; length: number }>({ width: 5.0, length: 5.0 });
  const [latestRawRSSI, setLatestRawRSSI] = useState<Record<string, any>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [refreshInterval, setRefreshInterval] = useState(2000);
  const [autoRefresh, setAutoRefresh] = useState(true);
  const [autoArranging, setAutoArranging] = useState(false);

  // Gateway management state
  const [gatewayFormData, setGatewayFormData] = useState({
    name: '',
    location_x: 0,
    location_y: 0,
    location_z: 1.2,
  });
  const [editingGatewayId, setEditingGatewayId] = useState<string | null>(null);
  const [isEditModalOpen, setIsEditModalOpen] = useState(false);
  const [editModalData, setEditModalData] = useState({ name: '', location_x: 0, location_y: 0, location_z: 1.2 });
  const [gatewaySubmitting, setGatewaySubmitting] = useState(false);
  const [gatewaySuccess, setGatewaySuccess] = useState<string | null>(null);
  const [gatewayError, setGatewayError] = useState<string | null>(null);

  // Individual Mobile Calibration State
  const [isCalibrateModalOpen, setIsCalibrateModalOpen] = useState(false);
  const [calibratingGateway, setCalibratingGateway] = useState<any>(null);
  const [calibrationMode, setCalibrationMode] = useState<'quick' | 'curve'>('quick');
  const [calibTxPower, setCalibTxPower] = useState<number>(-65);
  const [calibPathLoss, setCalibPathLoss] = useState<number>(2.2);
  const [calibNoiseSigma, setCalibNoiseSigma] = useState<number>(2.5);
  const [calibSamples, setCalibSamples] = useState<Array<{ distance: number; rssi: number }>>([
    { distance: 1.0, rssi: -65 },
    { distance: 2.0, rssi: -75 },
  ]);
  const [calibrationSubmitting, setCalibrationSubmitting] = useState(false);
  const [calibrationResult, setCalibrationResult] = useState<any>(null);

  // Fetch all monitoring data
  const fetchData = async () => {
    try {
      setError(null);

      // Fetch in parallel
      const results = await Promise.allSettled([
        apiService.getGateways(),
        apiService.getRSSIHistory(50),
        apiService.getLatestPosition(),
        apiService.getRoomDimensions(),
      ]);

      const [gatewaysRes, historyRes, positionRes, roomRes] = results;

      if (gatewaysRes.status === 'fulfilled') {
        setGateways(gatewaysRes.value.gateways || []);
      }
      if (historyRes.status === 'fulfilled') {
        setRSSIHistory(historyRes.value.readings || []);
      }
      if (positionRes.status === 'fulfilled') {
        setPosition(positionRes.value.position);
      }
      if (roomRes.status === 'fulfilled' && (roomRes.value as any)?.room) {
        setRoomDimensions((roomRes.value as any).room);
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

  // Receive live updates and auto-detection notifications without waiting for polling.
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

      setGateways((current) => {
        const exists = current.some((g) => g.gateway_id === reading.gateway_id);
        if (!exists) {
          fetchData();
          return current;
        }
        return current.map((gateway) =>
          gateway.gateway_id === reading.gateway_id
            ? { ...gateway, last_seen: reading.timestamp, is_active: true }
            : gateway
        );
      });
    });

    socket.on('gateway_discovered', (newGateway: any) => {
      if (!newGateway?.gateway_id) return;
      setGateways((current) => {
        const exists = current.some((g) => g.gateway_id === newGateway.gateway_id);
        if (exists) {
          return current.map((g) => (g.gateway_id === newGateway.gateway_id ? newGateway : g));
        }
        return [...current, newGateway];
      });
    });

    socket.on('gateway_updated', (updatedGateway: any) => {
      if (!updatedGateway?.gateway_id) return;
      setGateways((current) => {
        const exists = current.some((g) => g.gateway_id === updatedGateway.gateway_id);
        if (exists) {
          return current.map((g) => (g.gateway_id === updatedGateway.gateway_id ? updatedGateway : g));
        }
        return [...current, updatedGateway];
      });
    });

    socket.on('gateway_deleted', (payload: { gateway_id: string }) => {
      if (!payload?.gateway_id) return;
      setGateways((current) => current.filter((g) => g.gateway_id !== payload.gateway_id));
    });

    socket.on('gateways_reloaded', () => {
      fetchData();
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

  // Auto-arrange gateways geometrically
  const handleAutoArrange = async () => {
    try {
      setAutoArranging(true);
      setGatewayError(null);
      const shape = gateways.length === 3 ? 'triangle' : gateways.length === 5 ? 'pentagon' : 'auto';
      await apiService.autoLayoutGateways({ shape, apply: true });
      setGatewaySuccess(`Auto-arranged ${gateways.length} gateways into optimal ${shape} geometry!`);
      setTimeout(() => setGatewaySuccess(null), 3000);
      fetchData();
    } catch (err) {
      setGatewayError(err instanceof Error ? err.message : 'Auto-arrange failed');
    } finally {
      setAutoArranging(false);
    }
  };

  // Edit gateway handler
  const handleEditGateway = (gateway: any) => {
    setEditingGatewayId(gateway.gateway_id);
    const cleanName = (gateway.name || gateway.gateway_id).replace(/\s*\(Auto-Detected\)/gi, '').trim();
    setEditModalData({
      name: cleanName,
      location_x: gateway.location?.x ?? gateway.position?.x ?? gateway.location_x ?? 0,
      location_y: gateway.location?.y ?? gateway.position?.y ?? gateway.location_y ?? 0,
      location_z: gateway.location?.z ?? gateway.position?.z ?? gateway.location_z ?? 1.2,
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
      await apiService.updateGateway(editingGatewayId, {
        name: editModalData.name,
        location_x: editModalData.location_x,
        location_y: editModalData.location_y,
        location_z: editModalData.location_z,
      });
      setGatewaySuccess(`Gateway "${editModalData.name}" position updated successfully!`);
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

  // Calibration handlers
  const handleOpenCalibrateModal = (gateway: any) => {
    setCalibratingGateway(gateway);
    const calib = gateway.calibration || {};
    const liveRSSI = getLatestRSSI(gateway.gateway_id);
    const initialP0 = calib.tx_power !== undefined && calib.tx_power !== null ? calib.tx_power : (liveRSSI || -65);
    setCalibTxPower(initialP0);
    setCalibPathLoss(calib.path_loss_n !== undefined && calib.path_loss_n !== null ? calib.path_loss_n : 2.2);
    setCalibNoiseSigma(calib.noise_sigma !== undefined && calib.noise_sigma !== null ? calib.noise_sigma : 2.5);
    setCalibSamples([
      { distance: 1.0, rssi: initialP0 },
      { distance: 2.0, rssi: initialP0 - 10 },
    ]);
    setCalibrationResult(null);
    setIsCalibrateModalOpen(true);
  };

  const handleSaveDirectCalibration = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!calibratingGateway) return;
    try {
      setCalibrationSubmitting(true);
      setGatewayError(null);
      await apiService.calibrateGateway(calibratingGateway.gateway_id, {
        tx_power: calibTxPower,
        path_loss_n: calibPathLoss,
        noise_sigma: calibNoiseSigma,
      });
      setGatewaySuccess(`Individual calibration applied for ${calibratingGateway.name}!`);
      setTimeout(() => setGatewaySuccess(null), 3000);
      setIsCalibrateModalOpen(false);
      fetchData();
    } catch (err) {
      setGatewayError(err instanceof Error ? err.message : 'Calibration failed');
    } finally {
      setCalibrationSubmitting(false);
    }
  };

  const handleResetCalibration = async () => {
    if (!calibratingGateway) return;
    try {
      setCalibrationSubmitting(true);
      await apiService.calibrateGateway(calibratingGateway.gateway_id, { reset: true });
      setGatewaySuccess(`Reset calibration for ${calibratingGateway.name} to global defaults!`);
      setTimeout(() => setGatewaySuccess(null), 3000);
      setIsCalibrateModalOpen(false);
      fetchData();
    } catch (err) {
      setGatewayError(err instanceof Error ? err.message : 'Reset failed');
    } finally {
      setCalibrationSubmitting(false);
    }
  };

  const handleFitCurveCalibration = async () => {
    if (!calibratingGateway) return;
    try {
      setCalibrationSubmitting(true);
      setGatewayError(null);
      const res = await apiService.calibrateGateway(calibratingGateway.gateway_id, {
        samples: calibSamples.filter((s) => s.distance > 0 && s.rssi < 0),
      });
      setCalibrationResult(res.fit_summary);
      setGatewaySuccess(`Curve fitted successfully! Tx Power: ${res.fit_summary?.tx_power_1m} dBm, n: ${res.fit_summary?.path_loss_n}`);
      setTimeout(() => setGatewaySuccess(null), 4000);
      fetchData();
    } catch (err) {
      setGatewayError(err instanceof Error ? err.message : 'Fitting failed');
    } finally {
      setCalibrationSubmitting(false);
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
            <h1 className="text-3xl font-bold text-gray-900 dark:text-white mb-2 flex items-center gap-2">
              📡 BLE Gateway & Position Monitor
            </h1>
            <p className="text-gray-600 dark:text-gray-300">
              Real-time RSSI readings with trilateration positioning • Warehouse ({roomDimensions.width}m × {roomDimensions.length}m)
            </p>
          </div>
          <div className="flex gap-2 flex-wrap">
            {gateways.length >= 3 && (
              <button
                onClick={handleAutoArrange}
                disabled={autoArranging}
                className="px-4 py-2 bg-indigo-600 hover:bg-indigo-700 dark:bg-indigo-500 dark:hover:bg-indigo-600 text-white rounded-lg transition flex items-center gap-2 text-sm font-medium"
                title="Auto-arrange gateways geometrically across the room"
              >
                📐 {autoArranging ? 'Arranging...' : `Auto-Arrange (${gateways.length === 3 ? 'Triangle' : gateways.length === 5 ? 'Pentagon' : 'Grid'})`}
              </button>
            )}
            <button
              onClick={() => {
                const elem = document.getElementById('gateway-management');
                elem?.scrollIntoView({ behavior: 'smooth' });
              }}
              className="px-4 py-2 bg-purple-600 hover:bg-purple-700 dark:bg-purple-500 dark:hover:bg-purple-600 text-white rounded-lg transition flex items-center gap-2 text-sm font-medium"
            >
              ⚙️ Manage Gateways
            </button>
            <button
              onClick={fetchData}
              className="px-4 py-2 bg-blue-600 hover:bg-blue-700 dark:bg-blue-500 dark:hover:bg-blue-600 text-white rounded-lg transition text-sm font-medium"
            >
              🔄 Refresh
            </button>
            <button
              onClick={() => setAutoRefresh(!autoRefresh)}
              className={`px-4 py-2 rounded-lg transition text-sm font-medium ${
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
          {/* Gateway Status Cards or Skeleton Loaders */}
          {loading ? (
            [1, 2, 3].map((i) => (
              <div key={i} className="bg-card border border-border rounded-lg p-6 shadow-lg space-y-4">
                <Skeleton className="h-6 w-36" />
                <Skeleton className="h-10 w-24" />
                <Skeleton className="h-2 w-full rounded-full" />
                <Skeleton className="h-4 w-48" />
              </div>
            ))
          ) : gateways.length === 0 ? (
            <div className="col-span-1 lg:col-span-3 bg-card border border-dashed border-blue-500/40 rounded-xl p-8 text-center space-y-3">
              <div className="w-14 h-14 mx-auto rounded-full bg-blue-500/10 flex items-center justify-center text-blue-500">
                <Wifi className="w-8 h-8 animate-pulse" />
              </div>
              <h3 className="text-xl font-bold text-foreground">Waiting for BLE Mobile Gateways...</h3>
              <p className="text-sm text-muted-foreground max-w-lg mx-auto">
                Turn on the <strong>Warehouse Gateway</strong> app on your Android phones.
                As soon as a phone starts scanning and transmitting, the system will <strong>auto-detect</strong> it, assign default coordinates in the warehouse, and display it here automatically!
              </p>
              <div className="flex items-center justify-center gap-2 text-xs text-blue-500/90 pt-2">
                <span className="inline-block w-2 h-2 rounded-full bg-green-500 animate-ping"></span>
                <span>Auto-detection listener active on port 5000</span>
              </div>
            </div>
          ) : (
            gateways.map((gateway) => {
            const rssi = getLatestRSSI(gateway.gateway_id);
            const status = getSignalStatus(rssi);

            return (
              <div
                key={gateway.gateway_id}
                className="bg-card border border-border rounded-lg p-6 shadow-lg hover:shadow-xl transition flex flex-col justify-between"
              >
                <div>
                  {/* Header */}
                  <div className="flex items-center justify-between mb-4">
                    <div>
                      <h3 className="text-xl font-bold text-foreground">
                        {(gateway.name || gateway.gateway_id).replace(/\s*\(Auto-Detected\)/gi, '').trim()}
                      </h3>
                      <p className="text-xs text-muted-foreground font-mono mt-0.5">{gateway.gateway_id}</p>
                    </div>
                    <div className="flex items-center gap-2">
                      <div
                        className={`w-3.5 h-3.5 rounded-full ${
                          gateway.is_active ? 'bg-green-500' : 'bg-muted'
                        }`}
                        title={gateway.is_active ? 'Active' : 'Inactive'}
                      ></div>
                      <button
                        onClick={() => handleEditGateway(gateway)}
                        className="p-1.5 hover:bg-blue-500/20 rounded transition text-blue-500 dark:text-blue-400 hover:text-blue-600 dark:hover:text-blue-300"
                        title="Reposition gateway coordinates"
                      >
                        <Pencil className="w-4 h-4" />
                      </button>
                      <button
                        onClick={() => handleDeleteGateway(gateway.gateway_id, gateway.name)}
                        className="p-1.5 hover:bg-red-500/20 rounded transition text-red-500 dark:text-red-400 hover:text-red-600 dark:hover:text-red-300"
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

                  {/* Position & Calibration Info */}
                  <div className="text-sm text-foreground space-y-1 mb-2">
                    <div className="flex items-center gap-1.5">
                      <MapPin className="w-4 h-4 text-blue-500 shrink-0" />
                      <span>
                        <span className="text-muted-foreground">Position:</span> (
                        {(gateway.location?.x ?? gateway.position?.x ?? (gateway as any).location_x ?? 0).toFixed(2)},{' '}
                        {(gateway.location?.y ?? gateway.position?.y ?? (gateway as any).location_y ?? 0).toFixed(2)},{' '}
                        {(gateway.location?.z ?? gateway.position?.z ?? (gateway as any).location_z ?? 0).toFixed(2)})m
                      </span>
                    </div>

                    <div className="flex items-center gap-1.5 text-xs">
                      <Sliders className="w-3.5 h-3.5 text-purple-500 shrink-0" />
                      <span className="text-muted-foreground">
                        P₀: <span className="font-mono text-foreground font-semibold">{gateway.calibration?.tx_power ?? -65} dBm</span>
                        {' • '}n: <span className="font-mono text-foreground font-semibold">{gateway.calibration?.path_loss_n ?? 2.2}</span>
                        {gateway.calibration?.tx_power !== null && gateway.calibration?.tx_power !== undefined ? (
                          <span className="text-emerald-500 dark:text-emerald-400 font-medium ml-1.5 text-[11px]">✓ Calibrated</span>
                        ) : (
                          <span className="text-muted-foreground ml-1 text-[11px]">(Default)</span>
                        )}
                      </span>
                    </div>

                    {gateway.last_seen && (
                      <div className="text-xs text-muted-foreground pt-0.5">
                        Last seen: {convertToIST(gateway.last_seen)}
                      </div>
                    )}
                  </div>
                </div>

                {/* Action Buttons: Reposition Coordinates & Individual Calibration */}
                <div className="grid grid-cols-2 gap-2 mt-3">
                  <button
                    onClick={() => handleEditGateway(gateway)}
                    className="py-2 px-2 bg-blue-600/10 hover:bg-blue-600/20 text-blue-600 dark:text-blue-400 border border-blue-500/30 rounded-lg text-xs font-semibold flex items-center justify-center gap-1 transition"
                    title="Edit physical anchor coordinates (X, Y, Z)"
                  >
                    <MapPin className="w-3.5 h-3.5" />
                    Reposition
                  </button>
                  <button
                    onClick={() => handleOpenCalibrateModal(gateway)}
                    className="py-2 px-2 bg-purple-600/10 hover:bg-purple-600/20 text-purple-600 dark:text-purple-400 border border-purple-500/30 rounded-lg text-xs font-semibold flex items-center justify-center gap-1 transition"
                    title="Calibrate RF transmission power and path loss for this specific phone"
                  >
                    <Sliders className="w-3.5 h-3.5" />
                    Calibrate RF
                  </button>
                </div>
              </div>
            );
          }))}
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
                        <h3 className="font-semibold text-foreground">
                          {(gateway.name || gateway.gateway_id).replace(/\s*\(Auto-Detected\)/gi, '').trim()}
                        </h3>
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
                          X: <span className="font-mono text-blue-600 dark:text-blue-400">{(gateway.location?.x ?? gateway.position?.x ?? (gateway as any).location_x ?? 0).toFixed(2)}m</span>
                        </span>
                      </div>
                      <div className="flex items-center gap-1">
                        <MapPin className="w-3 h-3 text-green-500 dark:text-green-400" />
                        <span className="text-muted-foreground">
                          Y: <span className="font-mono text-green-600 dark:text-green-400">{(gateway.location?.y ?? gateway.position?.y ?? (gateway as any).location_y ?? 0).toFixed(2)}m</span>
                        </span>
                      </div>
                      <div className="flex items-center gap-1">
                        <MapPin className="w-3 h-3 text-purple-500 dark:text-purple-400" />
                        <span className="text-muted-foreground">
                          Z: <span className="font-mono text-purple-600 dark:text-purple-400">{(gateway.location?.z ?? gateway.position?.z ?? (gateway as any).location_z ?? 0).toFixed(2)}m</span>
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
        <DialogContent className="sm:max-w-[460px]">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Pencil className="w-5 h-5 text-blue-500" />
              Reposition Gateway Coordinates
            </DialogTitle>
            <DialogDescription>
              Enter the actual physical location coordinates for <strong>{editModalData.name || editingGatewayId}</strong>
            </DialogDescription>
          </DialogHeader>

          <form onSubmit={handleUpdateGatewayPosition} className="space-y-4">
            <div>
              <label className="block text-xs font-medium text-foreground mb-1">
                Gateway ID
              </label>
              <input
                type="text"
                value={editingGatewayId || ''}
                disabled
                className="w-full px-3 py-2 bg-muted text-muted-foreground rounded-lg border border-border font-mono text-sm outline-none cursor-not-allowed"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-foreground mb-1">
                Gateway Name
              </label>
              <input
                type="text"
                placeholder="e.g. Phone 1 (NW Corner)"
                value={editModalData.name}
                onChange={(e) =>
                  setEditModalData({ ...editModalData, name: e.target.value })
                }
                className="w-full px-3 py-2 bg-background text-foreground rounded-lg border border-border focus:border-blue-500 focus:ring-2 focus:ring-blue-500/20 outline-none text-sm"
                disabled={gatewaySubmitting}
                required
              />
            </div>

            <div className="grid grid-cols-3 gap-3">
              <div>
                <label className="block text-xs font-medium text-foreground mb-1">
                  X Position (m) *
                </label>
                <input
                  type="number"
                  step="0.05"
                  value={editModalData.location_x}
                  onChange={(e) =>
                    setEditModalData({ ...editModalData, location_x: parseFloat(e.target.value) || 0 })
                  }
                  className="w-full px-3 py-2 bg-background text-foreground rounded-lg border border-border focus:border-blue-500 focus:ring-2 focus:ring-blue-500/20 outline-none font-mono text-sm"
                  disabled={gatewaySubmitting}
                  required
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-foreground mb-1">
                  Y Position (m) *
                </label>
                <input
                  type="number"
                  step="0.05"
                  value={editModalData.location_y}
                  onChange={(e) =>
                    setEditModalData({ ...editModalData, location_y: parseFloat(e.target.value) || 0 })
                  }
                  className="w-full px-3 py-2 bg-background text-foreground rounded-lg border border-border focus:border-blue-500 focus:ring-2 focus:ring-blue-500/20 outline-none font-mono text-sm"
                  disabled={gatewaySubmitting}
                  required
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-foreground mb-1">
                  Z Height (m)
                </label>
                <input
                  type="number"
                  step="0.05"
                  value={editModalData.location_z}
                  onChange={(e) =>
                    setEditModalData({ ...editModalData, location_z: parseFloat(e.target.value) || 0 })
                  }
                  className="w-full px-3 py-2 bg-background text-foreground rounded-lg border border-border focus:border-blue-500 focus:ring-2 focus:ring-blue-500/20 outline-none font-mono text-sm"
                  disabled={gatewaySubmitting}
                  required
                />
              </div>
            </div>

            <div className="p-3 bg-muted/60 rounded-lg text-xs text-muted-foreground space-y-1">
              <div className="font-semibold text-foreground flex items-center gap-1">
                <MapPin className="w-3.5 h-3.5 text-blue-500" /> Room Dimensions: {roomDimensions.width}m × {roomDimensions.length}m
              </div>
              <div>Enter physical measured coordinates (X, Y) relative to the room origin (0, 0). Standard desk/tripod height is ~1.2m.</div>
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
                className="px-4 py-2 bg-muted hover:bg-muted/80 text-foreground rounded-lg font-medium transition text-sm"
                disabled={gatewaySubmitting}
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={gatewaySubmitting}
                className="px-4 py-2 bg-blue-600 hover:bg-blue-700 dark:bg-blue-500 dark:hover:bg-blue-600 disabled:bg-muted disabled:text-muted-foreground text-white rounded-lg font-medium transition text-sm"
              >
                {gatewaySubmitting ? 'Updating...' : '✓ Save Actual Coordinates'}
              </button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Individual Mobile Calibration Modal */}
      <Dialog open={isCalibrateModalOpen} onOpenChange={setIsCalibrateModalOpen}>
        <DialogContent className="sm:max-w-[500px]">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Sliders className="w-5 h-5 text-purple-500" />
              Individual Mobile RF Calibration
            </DialogTitle>
            <DialogDescription>
              Compensate antenna differences for <strong>{(calibratingGateway?.name || calibratingGateway?.gateway_id)?.replace(/\s*\(Auto-Detected\)/gi, '').trim()}</strong>
            </DialogDescription>
          </DialogHeader>

          {/* Mode Switcher */}
          <div className="flex bg-muted p-1 rounded-lg text-xs font-medium">
            <button
              type="button"
              onClick={() => setCalibrationMode('quick')}
              className={`flex-1 py-1.5 rounded-md transition ${calibrationMode === 'quick' ? 'bg-background shadow text-foreground' : 'text-muted-foreground hover:text-foreground'}`}
            >
              ⚡ 1-Meter Quick Calibrate
            </button>
            <button
              type="button"
              onClick={() => setCalibrationMode('curve')}
              className={`flex-1 py-1.5 rounded-md transition ${calibrationMode === 'curve' ? 'bg-background shadow text-foreground' : 'text-muted-foreground hover:text-foreground'}`}
            >
              📐 Multi-Point Log Fitting
            </button>
          </div>

          {calibrationMode === 'quick' ? (
            <form onSubmit={handleSaveDirectCalibration} className="space-y-4 pt-1">
              {/* Live Signal Reader */}
              <div className="p-3 bg-blue-500/10 border border-blue-500/30 rounded-lg flex items-center justify-between">
                <div>
                  <div className="text-xs text-muted-foreground">Current Live RSSI:</div>
                  <div className="text-xl font-bold font-mono text-blue-500">
                    {calibratingGateway ? (getLatestRSSI(calibratingGateway.gateway_id) ?? '—') : '—'} dBm
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    const live = calibratingGateway ? getLatestRSSI(calibratingGateway.gateway_id) : null;
                    if (live) setCalibTxPower(live);
                  }}
                  className="px-2.5 py-1.5 bg-blue-600 hover:bg-blue-700 text-white rounded text-xs font-medium transition"
                >
                  Capture Live as 1m Power
                </button>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-foreground mb-1">
                    Tx Power at 1m (P₀ in dBm) *
                  </label>
                  <input
                    type="number"
                    step="0.5"
                    value={calibTxPower}
                    onChange={(e) => setCalibTxPower(parseFloat(e.target.value) || -65)}
                    className="w-full px-3 py-2 bg-background text-foreground rounded-lg border border-border focus:border-purple-500 focus:ring-2 focus:ring-purple-500/20 outline-none font-mono text-sm"
                    required
                  />
                  <span className="text-[10px] text-muted-foreground">Measured RSSI at exactly 1 meter</span>
                </div>
                <div>
                  <label className="block text-xs font-medium text-foreground mb-1">
                    Path Loss Exponent (n) *
                  </label>
                  <input
                    type="number"
                    step="0.05"
                    min="1.2"
                    max="4.5"
                    value={calibPathLoss}
                    onChange={(e) => setCalibPathLoss(parseFloat(e.target.value) || 2.2)}
                    className="w-full px-3 py-2 bg-background text-foreground rounded-lg border border-border focus:border-purple-500 focus:ring-2 focus:ring-purple-500/20 outline-none font-mono text-sm"
                    required
                  />
                  <span className="text-[10px] text-muted-foreground">Indoor default is ~2.0 to 2.4</span>
                </div>
              </div>

              <div>
                <label className="block text-xs font-medium text-foreground mb-1">
                  Noise Sigma (σ in dB)
                </label>
                <input
                  type="number"
                  step="0.1"
                  min="0.5"
                  max="8.0"
                  value={calibNoiseSigma}
                  onChange={(e) => setCalibNoiseSigma(parseFloat(e.target.value) || 2.5)}
                  className="w-full px-3 py-2 bg-background text-foreground rounded-lg border border-border focus:border-purple-500 focus:ring-2 focus:ring-purple-500/20 outline-none font-mono text-sm"
                />
                <span className="text-[10px] text-muted-foreground">Gaussian measurement noise spread (default: 2.5)</span>
              </div>

              <div className="flex gap-2 pt-2">
                <button
                  type="button"
                  onClick={handleResetCalibration}
                  className="px-3 py-2 bg-muted hover:bg-muted/80 text-foreground rounded-lg font-medium transition text-xs"
                  disabled={calibrationSubmitting}
                >
                  ↺ Reset to Default
                </button>
                <button
                  type="submit"
                  disabled={calibrationSubmitting}
                  className="flex-1 px-4 py-2 bg-purple-600 hover:bg-purple-700 text-white rounded-lg font-medium transition text-xs"
                >
                  {calibrationSubmitting ? 'Saving...' : '✓ Save Individual Calibration'}
                </button>
              </div>
            </form>
          ) : (
            <div className="space-y-4 pt-1">
              <p className="text-xs text-muted-foreground">
                Enter at least 2 empirical distance samples with their measured RSSI values. The edge server will calculate the optimal logarithmic regression fit:
              </p>

              <div className="space-y-2">
                {calibSamples.map((sample, idx) => (
                  <div key={idx} className="flex items-center gap-2">
                    <span className="text-xs text-muted-foreground font-mono w-6">#{idx + 1}</span>
                    <div className="flex-1">
                      <input
                        type="number"
                        step="0.1"
                        placeholder="Distance (m)"
                        value={sample.distance}
                        onChange={(e) => {
                          const val = parseFloat(e.target.value) || 0;
                          setCalibSamples(calibSamples.map((s, i) => i === idx ? { ...s, distance: val } : s));
                        }}
                        className="w-full px-2.5 py-1.5 bg-background text-foreground rounded border border-border text-xs font-mono"
                      />
                    </div>
                    <span className="text-xs text-muted-foreground">m :</span>
                    <div className="flex-1">
                      <input
                        type="number"
                        step="0.5"
                        placeholder="RSSI (dBm)"
                        value={sample.rssi}
                        onChange={(e) => {
                          const val = parseFloat(e.target.value) || 0;
                          setCalibSamples(calibSamples.map((s, i) => i === idx ? { ...s, rssi: val } : s));
                        }}
                        className="w-full px-2.5 py-1.5 bg-background text-foreground rounded border border-border text-xs font-mono"
                      />
                    </div>
                    <span className="text-xs text-muted-foreground">dBm</span>
                    {calibSamples.length > 2 && (
                      <button
                        type="button"
                        onClick={() => setCalibSamples(calibSamples.filter((_, i) => i !== idx))}
                        className="p-1 text-red-400 hover:text-red-500"
                      >
                        <X className="w-4 h-4" />
                      </button>
                    )}
                  </div>
                ))}
              </div>

              {calibSamples.length < 5 && (
                <button
                  type="button"
                  onClick={() => setCalibSamples([...calibSamples, { distance: (calibSamples.length + 1) * 1.0, rssi: -70 - calibSamples.length * 6 }])}
                  className="text-xs text-purple-500 hover:text-purple-400 font-medium flex items-center gap-1"
                >
                  <Plus className="w-3.5 h-3.5" /> Add Distance Sample Point
                </button>
              )}

              {calibrationResult && (
                <div className="p-3 bg-emerald-500/10 border border-emerald-500/30 rounded-lg text-xs space-y-1">
                  <div className="font-semibold text-emerald-500">✓ Fitted Parameters:</div>
                  <div className="grid grid-cols-3 gap-1 font-mono text-foreground">
                    <div>P₀: {calibrationResult.tx_power_1m} dBm</div>
                    <div>n: {calibrationResult.path_loss_n}</div>
                    <div>σ: {calibrationResult.noise_sigma} dB</div>
                  </div>
                </div>
              )}

              <div className="flex gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setIsCalibrateModalOpen(false)}
                  className="px-3 py-2 bg-muted hover:bg-muted/80 text-foreground rounded-lg font-medium transition text-xs"
                >
                  Close
                </button>
                <button
                  type="button"
                  onClick={handleFitCurveCalibration}
                  disabled={calibrationSubmitting || calibSamples.length < 2}
                  className="flex-1 px-4 py-2 bg-purple-600 hover:bg-purple-700 text-white rounded-lg font-medium transition text-xs"
                >
                  {calibrationSubmitting ? 'Fitting Curve...' : '⚡ Calculate & Apply Curve Fit'}
                </button>
              </div>
            </div>
          )}
        </DialogContent>
      </Dialog>
    </DashboardLayout>
  );
}
