import { useState, useEffect } from 'react';
import { DashboardLayout } from '@/components/layout/DashboardLayout';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { AlertTriangle, Camera, Wifi, RefreshCw, Trash2, Plus, X, Layers, Eye, ExternalLink, Info } from 'lucide-react';

interface ForkliftCamera {
  id: string;
  ip: string | null;
  status: string;
  stream_url: string | null;
}

const API_BASE = import.meta.env.VITE_API_URL || 'http://localhost:5000/api';
const API_HOST = API_BASE.replace('/api', '');

export default function ForkliftMonitor() {
  const [forklifts, setForklifts] = useState<ForkliftCamera[]>([]);
  const [selectedForklift, setSelectedForklift] = useState<string>('forklift_1');
  const [cameraIp, setCameraIp] = useState<string>('');
  const [showIpInput, setShowIpInput] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showAddForkliftModal, setShowAddForkliftModal] = useState(false);
  const [newForkliftId, setNewForkliftId] = useState<string>('');
  const [streamMode, setStreamMode] = useState<'annotated' | 'raw' | 'direct'>('annotated');
  const [refreshKey, setRefreshKey] = useState(0);

  // Fetch forklift list on mount
  useEffect(() => {
    fetchForkliftList();
    
    // Refresh forklift list every 10 seconds to detect newly discovered forklifts from RSSI
    const interval = setInterval(fetchForkliftList, 10000);
    return () => clearInterval(interval);
  }, []);

  const fetchForkliftList = async () => {
    try {
      setError(null);
      const response = await fetch(`${API_BASE}/camera/forklifts`);
      
      if (response.ok) {
        const data = await response.json();
        setForklifts(data.forklifts);
        
        // Set first available forklift as selected, or default to forklift-001
        if (data.forklifts.length > 0) {
          const defaultForklift = data.forklifts.find((f: ForkliftCamera) => f.id === 'forklift-001') || data.forklifts[0];
          setSelectedForklift(defaultForklift.id);
        }
      } else {
        setError('Failed to fetch forklift list');
      }
    } catch (err) {
      setError('Failed to connect to camera service');
      console.error('Error fetching forklift list:', err);
    } finally {
      setLoading(false);
    }
  };

  const registerCamera = async () => {
    if (!cameraIp) {
      setError('Please enter camera IP address');
      return;
    }

    try {
      setError(null);
      const response = await fetch(`${API_BASE}/camera/${selectedForklift}/register`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ip: cameraIp })
      });

      if (response.ok) {
        const data = await response.json();
        setCameraIp('');
        setShowIpInput(false);
        await fetchForkliftList();
      } else {
        setError('Failed to register camera');
      }
    } catch (err) {
      setError('Error registering camera');
      console.error('Error:', err);
    }
  };

  const unregisterCamera = async () => {
    try {
      setError(null);
      const response = await fetch(`${API_BASE}/camera/${selectedForklift}/unregister`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' }
      });

      if (response.ok) {
        await fetchForkliftList();
      } else {
        setError('Failed to unregister camera');
      }
    } catch (err) {
      setError('Error unregistering camera');
      console.error('Error:', err);
    }
  };

  const addForklift = async () => {
    if (!newForkliftId.trim()) {
      setError('Please enter a forklift ID');
      return;
    }

    try {
      setError(null);
      const response = await fetch(`${API_BASE}/camera/${newForkliftId}/register`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ip: null })
      });

      if (response.ok) {
        setNewForkliftId('');
        setShowAddForkliftModal(false);
        await fetchForkliftList();
      } else {
        setError('Failed to add forklift');
      }
    } catch (err) {
      setError('Error adding forklift');
      console.error('Error:', err);
    }
  };

  const deleteForklift = async (forkliftId: string) => {
    if (forkliftId === 'forklift-001') {
      setError('Cannot delete forklift-001 (default forklift)');
      return;
    }

    try {
      setError(null);
      const response = await fetch(`${API_BASE}/camera/${forkliftId}/delete`, {
        method: 'DELETE',
        headers: { 'Content-Type': 'application/json' }
      });

      if (response.ok) {
        await fetchForkliftList();
        // If deleted forklift was selected, switch to forklift-001
        if (selectedForklift === forkliftId) {
          setSelectedForklift('forklift-001');
        }
      } else {
        setError('Failed to delete forklift');
      }
    } catch (err) {
      setError('Error deleting forklift');
      console.error('Error:', err);
    }
  };

  const currentForklift = forklifts.find(f => f.id === selectedForklift);
  const streamUrl = currentForklift?.stream_url ? `${API_HOST}${currentForklift.stream_url}` : '';

  return (
    <DashboardLayout>
      <div className="space-y-6">
        {/* Header */}
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-3xl font-bold flex items-center gap-2">
              <Camera className="w-8 h-8" />
              Forklift Monitor
            </h1>
            <p className="text-muted-foreground">Live camera streams for forklift fleet</p>
          </div>
          <Button variant="outline" onClick={fetchForkliftList}>
            <RefreshCw className="w-4 h-4 mr-2" />
            Refresh
          </Button>
        </div>

        {/* Forklift Selection */}
        <Card>
          <CardHeader>
            <div className="flex items-center justify-between">
              <div>
                <CardTitle>Select Forklift</CardTitle>
                <CardDescription>Choose which forklift camera to monitor</CardDescription>
              </div>
              <Button 
                onClick={() => setShowAddForkliftModal(true)}
                variant="outline"
                size="sm"
              >
                <Plus className="w-4 h-4 mr-2" />
                Add Forklift
              </Button>
            </div>
          </CardHeader>
          <CardContent>
            {loading ? (
              <div className="flex gap-2">
                <Skeleton className="h-10 w-28 rounded-lg" />
                <Skeleton className="h-10 w-28 rounded-lg" />
              </div>
            ) : (
              <div className="flex gap-2 flex-wrap items-center">
                {forklifts.map((forklift) => (
                  <div key={forklift.id} className="relative flex items-center">
                    <Button
                      onClick={() => setSelectedForklift(forklift.id)}
                      variant={selectedForklift === forklift.id ? 'default' : 'outline'}
                      className="relative pr-8"
                    >
                      {forklift.id}
                      {forklift.status === 'online' && (
                        <span className="absolute top-0 right-0 w-3 h-3 bg-green-500 rounded-full -mr-1 -mt-1"></span>
                      )}
                    </Button>
                    {forklift.id !== 'forklift-001' && (
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          deleteForklift(forklift.id);
                        }}
                        className="ml-1 p-1 text-muted-foreground hover:text-red-500 dark:hover:text-red-400 hover:bg-red-500/10 rounded transition"
                        title={`Delete ${forklift.id}`}
                      >
                        <X className="w-4 h-4" />
                      </button>
                    )}
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        {/* Add Forklift Modal */}
        {showAddForkliftModal && (
          <Card className="border-blue-500 bg-blue-500/10">
            <CardHeader>
              <CardTitle>Add Forklift (Testing)</CardTitle>
              <CardDescription>Create a new forklift entry for testing multi-camera functionality</CardDescription>
            </CardHeader>
            <CardContent>
              <div className="space-y-3">
                <div>
                  <label className="block text-sm font-medium mb-2">Forklift ID</label>
                  <Input
                    placeholder="e.g., forklift-002"
                    value={newForkliftId}
                    onChange={(e) => setNewForkliftId(e.target.value)}
                  />
                </div>
                <div className="flex gap-2">
                  <Button onClick={addForklift}>
                    <Plus className="w-4 h-4 mr-2" />
                    Create Forklift
                  </Button>
                  <Button 
                    variant="outline" 
                    onClick={() => {
                      setShowAddForkliftModal(false);
                      setNewForkliftId('');
                    }}
                  >
                    Cancel
                  </Button>
                </div>
              </div>
            </CardContent>
          </Card>
        )}

        {/* Status Alerts */}
        {error && (
          <Alert className="border-red-500 bg-red-500/10">
            <AlertTriangle className="h-4 w-4 text-red-600 dark:text-red-400" />
            <AlertDescription className="text-red-800 dark:text-red-300">{error}</AlertDescription>
          </Alert>
        )}

        {currentForklift && currentForklift.status === 'online' && (
          <Alert className="border-green-500 bg-green-500/10">
            <AlertDescription className="text-green-800 dark:text-green-300">
              ✓ Camera online - {currentForklift.ip}
            </AlertDescription>
          </Alert>
        )}

        {currentForklift && currentForklift.status === 'offline' && currentForklift.ip && (
          <Alert className="border-yellow-500 bg-yellow-500/10">
            <AlertTriangle className="h-4 w-4 text-yellow-600 dark:text-yellow-400" />
            <AlertDescription className="text-yellow-800 dark:text-yellow-300">
              ⚠️ Camera offline - Last IP: {currentForklift.ip}
            </AlertDescription>
          </Alert>
        )}

        {currentForklift && !currentForklift.ip && (
          <Alert className="border-blue-500 bg-blue-500/10">
            <AlertTriangle className="h-4 w-4 text-blue-600 dark:text-blue-400" />
            <AlertDescription className="text-blue-800 dark:text-blue-300">
              📡 No camera registered for {selectedForklift}
            </AlertDescription>
          </Alert>
        )}

        {/* Camera Management */}
        <Card>
          <CardHeader>
            <CardTitle>Camera Configuration</CardTitle>
            <CardDescription>Register or update camera for {selectedForklift}</CardDescription>
          </CardHeader>
          <CardContent>
            <div className="space-y-3">
              {showIpInput ? (
                <div className="flex gap-2">
                  <Input
                    placeholder="e.g., 192.168.1.100"
                    value={cameraIp}
                    onChange={(e) => setCameraIp(e.target.value)}
                  />
                  <Button onClick={registerCamera}>Register</Button>
                  <Button variant="outline" onClick={() => setShowIpInput(false)}>Cancel</Button>
                </div>
              ) : (
                <div className="flex gap-2">
                  <Button onClick={() => setShowIpInput(true)}>
                    <Wifi className="w-4 h-4 mr-2" />
                    {currentForklift?.ip ? 'Update Camera IP' : 'Register Camera'}
                  </Button>
                  {currentForklift?.ip && (
                    <Button 
                      variant="destructive" 
                      onClick={unregisterCamera}
                    >
                      <Trash2 className="w-4 h-4 mr-2" />
                      Unregister
                    </Button>
                  )}
                </div>
              )}
              {currentForklift?.ip && (
                <p className="text-sm text-muted-foreground">Current IP: <span className="font-mono">{currentForklift.ip}</span></p>
              )}
            </div>
          </CardContent>
        </Card>

        {/* Camera Stream Player */}
        <Card>
          <CardHeader>
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div>
                <CardTitle className="flex items-center gap-2">
                  <Camera className="w-5 h-5 text-blue-500" />
                  Live Camera Feed
                </CardTitle>
                <CardDescription>
                  {selectedForklift} • {currentForklift?.ip ? `IP: ${currentForklift.ip}` : 'No camera IP registered'}
                  {currentForklift?.status === 'online' ? (
                    <span className="ml-2 text-green-600 dark:text-green-400 font-semibold">• Live Online</span>
                  ) : (
                    <span className="ml-2 text-yellow-600 dark:text-yellow-400">• Standby / Offline</span>
                  )}
                </CardDescription>
              </div>
              <div className="flex items-center gap-2 flex-wrap">
                <Button
                  size="sm"
                  variant={streamMode === 'annotated' ? 'default' : 'outline'}
                  onClick={() => {
                    setError(null);
                    setStreamMode('annotated');
                  }}
                  title="YOLOv8 Detection Boxes & Fork Active ROI"
                >
                  <Layers className="w-4 h-4 mr-1.5" />
                  AI Annotated
                </Button>
                <Button
                  size="sm"
                  variant={streamMode === 'raw' ? 'default' : 'outline'}
                  onClick={() => {
                    setError(null);
                    setStreamMode('raw');
                  }}
                  title="Raw 15 FPS video through backend relay"
                >
                  <Eye className="w-4 h-4 mr-1.5" />
                  Raw Relay
                </Button>
                {currentForklift?.ip && (
                  <Button
                    size="sm"
                    variant={streamMode === 'direct' ? 'default' : 'outline'}
                    onClick={() => {
                      setError(null);
                      setStreamMode('direct');
                    }}
                    title="Direct connection to ESP32 hardware"
                  >
                    <ExternalLink className="w-4 h-4 mr-1.5" />
                    Direct Hardware
                  </Button>
                )}
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => {
                    setError(null);
                    setRefreshKey(prev => prev + 1);
                    fetchForkliftList();
                  }}
                  title="Reconnect and refresh video stream"
                >
                  <RefreshCw className="w-4 h-4" />
                </Button>
              </div>
            </div>
          </CardHeader>
          <CardContent>
            {streamMode === 'direct' && currentForklift?.ip ? (
              <div className="space-y-3">
                <div className="bg-black rounded-lg overflow-hidden aspect-video flex items-center justify-center relative shadow-inner">
                  <img
                    key={`direct-${currentForklift.ip}-${refreshKey}`}
                    src={`http://${currentForklift.ip}/`}
                    alt="Direct ESP32 Camera Stream"
                    className="w-full h-full object-contain"
                    onError={() => setError('Direct hardware stream unreachable. Ensure ESP32-CAM is powered on and reachable.')}
                  />
                </div>
                <p className="text-xs text-muted-foreground flex items-center gap-1.5">
                  <span className="w-2 h-2 rounded-full bg-blue-500 animate-pulse"></span>
                  Streaming directly from ESP32 hardware at <code className="bg-muted px-1.5 py-0.5 rounded font-mono">http://{currentForklift.ip}/</code>.
                </p>
              </div>
            ) : (
              <div className="space-y-3">
                <div className="bg-black rounded-lg overflow-hidden aspect-video flex items-center justify-center relative shadow-inner">
                  <img
                    key={`relay-${streamMode}-${selectedForklift}-${refreshKey}`}
                    src={`${API_HOST}/api/camera/stream?annotate=${streamMode === 'annotated'}&k=${refreshKey}`}
                    alt={`${selectedForklift} Camera Stream`}
                    className="w-full h-full object-contain"
                    onError={() => setError('Stream relay reconnecting... If camera is busy, please close any direct browser tabs.')}
                  />
                </div>
                <div className="flex flex-col sm:flex-row sm:items-center justify-between text-xs text-muted-foreground gap-1">
                  <span className="flex items-center gap-1.5">
                    <span className={`w-2 h-2 rounded-full ${currentForklift?.status === 'online' ? 'bg-green-500' : 'bg-yellow-500'} animate-pulse`}></span>
                    Backend Relay Mode: <strong className="text-foreground">{streamMode === 'annotated' ? 'YOLOv8 Detection + Fork ROI' : 'Raw Relay'}</strong>
                  </span>
                  <span>10-15 FPS • Multi-Client Zero-Contention Relay</span>
                </div>
              </div>
            )}
          </CardContent>
        </Card>

        {/* Informational Tip Alert */}
        <Alert className="border-blue-500 bg-blue-500/10">
          <Info className="h-4 w-4 text-blue-600 dark:text-blue-400" />
          <AlertDescription className="text-blue-800 dark:text-blue-300 text-sm">
            <strong>Single-Client Hardware Tip:</strong> The AI-Thinker ESP32-CAM serves only 1 HTTP stream client at a time. The central backend relay connects to the ESP32 and broadcasts the stream to multiple dashboard viewers simultaneously. <strong>Please close any direct <code className="font-mono bg-blue-500/20 px-1 rounded">http://192.168.29.232/</code> browser tabs</strong> so the laptop backend relay can ingest video without socket contention.
          </AlertDescription>
        </Alert>

        {/* Stream Info */}
        {currentForklift?.ip && (
          <Card>
            <CardHeader>
              <CardTitle>Camera Details</CardTitle>
            </CardHeader>
            <CardContent>
              <div className="space-y-2 text-sm">
                <p><span className="font-semibold">Forklift:</span> {selectedForklift}</p>
                <p><span className="font-semibold">IP Address:</span> <code className="bg-muted px-2 py-1 rounded">{currentForklift.ip}</code></p>
                <p><span className="font-semibold">Status:</span> {currentForklift.status === 'online' ? '✓ Online' : '✗ Offline'}</p>
                <p><span className="font-semibold">Stream Type:</span> MJPEG</p>
                <p><span className="font-semibold">Resolution:</span> 640×480 @ 30 FPS</p>
                <p><span className="font-semibold">Stream URL:</span> <code className="bg-muted px-2 py-1 rounded text-xs">/api/camera/{selectedForklift}/stream</code></p>
              </div>
            </CardContent>
          </Card>
        )}

      </div>
    </DashboardLayout>
  );
}
