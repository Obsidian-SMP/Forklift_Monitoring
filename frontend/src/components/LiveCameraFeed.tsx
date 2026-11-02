// ==============================================================================
// File: src/components/LiveCameraFeed.tsx
// Description: Live MJPEG Camera Stream & Real-Time YOLOv8 Object Detection UI.
// Purpose: Displays low-latency video feed from the central camera relay, visualizes
//          YOLOv8 bounding boxes, renders live detection cards with confidence meters,
//          overlays the Paper 3 ROI mask, and allows dynamic ESP32-CAM IP connection.
// ==============================================================================

import React, { useState, useEffect } from 'react';
import {
  Video,
  Eye,
  RefreshCw,
  Box,
  ShieldCheck,
  CheckCircle2,
  AlertCircle,
  Wifi,
  Sparkles,
  Layers,
  Crosshair,
  ArrowRight,
  Maximize2,
} from 'lucide-react';
import { socketService } from '../services/socket';
import { api } from '../services/api';
import { CameraDetectionItem, CameraStatusResponse } from '../types';

interface LiveCameraFeedProps {
  loadedSku?: string | null;
  forkliftStatus?: string;
  streamUrl?: string;
}

export const LiveCameraFeed: React.FC<LiveCameraFeedProps> = ({
  loadedSku,
  forkliftStatus = 'idle',
}) => {
  const [isAnnotated, setIsAnnotated] = useState(false);
  const [showRoi, setShowRoi] = useState(true);
  const [streamError, setStreamError] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);

  // Real-time camera & vision metrics
  const [detections, setDetections] = useState<CameraDetectionItem[]>([]);
  const [cameraStatus, setCameraStatus] = useState<CameraStatusResponse | null>(null);
  const [isConnecting, setIsConnecting] = useState(false);
  const [customIp, setCustomIp] = useState('');
  const [connectMessage, setConnectMessage] = useState<string | null>(null);

  // Build stream URL: Raw stream at 15 FPS for real-time smoothness, or Annotated when toggled
  const activeStreamUrl = `/api/camera/stream?fps=15&annotate=${isAnnotated}&k=${refreshKey}`;


  // Initial and periodic fetch of camera status
  const fetchStatus = async () => {
    try {
      const res = await api.getCameraStatus();
      setCameraStatus(res);
      if (res.latest_detections && res.latest_detections.length > 0) {
        setDetections(res.latest_detections);
      }
    } catch (err) {
      // Backend might be reloading
    }
  };

  useEffect(() => {
    fetchStatus();
    const interval = setInterval(fetchStatus, 3000);
    return () => clearInterval(interval);
  }, []);

  // Listen to real-time YOLO detections via WebSocket
  useEffect(() => {
    const unsub = socketService.onCameraDetections((payload) => {
      if (payload?.detections) {
        setDetections(payload.detections);
      }
    });
    return () => {
      unsub();
    };
  }, []);

  const handleRefresh = () => {
    setStreamError(false);
    setRefreshKey((prev) => prev + 1);
    fetchStatus();
  };

  const handleConnectCamera = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!customIp.trim()) return;

    setIsConnecting(true);
    setConnectMessage(null);
    try {
      const cleanIp = customIp.replace(/^https?:\/\//, '').replace(/\/.*$/, '').trim();
      const res = await api.registerCamera(cleanIp);
      setConnectMessage(`Connected to ${res.stream_url}`);
      setCustomIp('');
      handleRefresh();
    } catch (err: any) {
      setConnectMessage(`Failed: ${err.message || 'Check IP'}`);
    } finally {
      setIsConnecting(false);
      setTimeout(() => setConnectMessage(null), 5000);
    }
  };

  // Helper for color coding classes
  const getClassBadgeStyle = (cls: string) => {
    switch (cls.toLowerCase()) {
      case 'black_box':
        return 'bg-zinc-800 text-zinc-200 border-zinc-700';
      case 'blue_box':
        return 'bg-blue-500/20 text-blue-400 border-blue-500/40';
      case 'red_box':
        return 'bg-rose-500/20 text-rose-400 border-rose-500/40';
      case 'bottle':
        return 'bg-cyan-500/20 text-cyan-400 border-cyan-500/40';
      case 'ponds':
        return 'bg-purple-500/20 text-purple-400 border-purple-500/40';
      default:
        return 'bg-emerald-500/20 text-emerald-400 border-emerald-500/40';
    }
  };

  return (
    <div className="flex flex-col gap-4">
      {/* --------------------------------------------------------------------- */}
      {/* 1. Header Toolbar */}
      {/* --------------------------------------------------------------------- */}
      <div className="flex flex-wrap items-center justify-between gap-3 bg-gray-900/70 p-3.5 rounded-2xl border border-gray-800 backdrop-blur-md">
        <div className="flex items-center gap-3">
          <div className="h-10 w-10 rounded-xl bg-blue-600/20 border border-blue-500/30 flex items-center justify-center text-blue-400">
            <Video className="h-5 w-5" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h3 className="font-['Outfit'] font-semibold text-sm text-white">
                ESP32-CAM Mast Vision Relay
              </h3>
              <span
                className={`flex items-center gap-1 text-[10px] font-mono font-bold px-2 py-0.5 rounded-full ${
                  cameraStatus?.online
                    ? 'bg-emerald-500/20 text-emerald-400 border border-emerald-500/30'
                    : 'bg-amber-500/20 text-amber-400 border border-amber-500/30'
                }`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    cameraStatus?.online ? 'bg-emerald-400 animate-pulse' : 'bg-amber-400'
                  }`}
                />
                {cameraStatus?.online ? 'LIVE 10 FPS' : 'STANDBY'}
              </span>
            </div>
            <p className="text-xs text-gray-400 flex items-center gap-2 mt-0.5">
              <span>Model: <span className="font-mono text-gray-300 font-semibold">{cameraStatus?.model_name || 'my_model.pt'}</span></span>
              <span>•</span>
              <span>Classes: <span className="text-blue-400 font-semibold">{cameraStatus?.classes?.length || 5}</span></span>
            </p>
          </div>
        </div>

        {/* Action Controls */}
        <div className="flex items-center gap-2">
          {/* Annotated vs Raw Stream Toggle */}
          <button
            onClick={() => setIsAnnotated(!isAnnotated)}
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold border transition-all ${
              isAnnotated
                ? 'bg-blue-600/20 border-blue-500/50 text-blue-400 shadow-sm shadow-blue-500/10'
                : 'bg-gray-800/80 border-gray-700 text-gray-400 hover:text-white'
            }`}
            title="Toggle YOLOv8 visual bounding boxes"
          >
            <Sparkles className="h-3.5 w-3.5" />
            {isAnnotated ? 'AI BBoxes: ON' : 'Raw Stream'}
          </button>

          {/* Paper 3 ROI Mask Toggle */}
          <button
            onClick={() => setShowRoi(!showRoi)}
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold border transition-all ${
              showRoi
                ? 'bg-emerald-600/20 border-emerald-500/50 text-emerald-400'
                : 'bg-gray-800/80 border-gray-700 text-gray-400 hover:text-white'
            }`}
            title="Toggle Forklift Pallet Region of Interest Mask"
          >
            <Eye className="h-3.5 w-3.5" />
            ROI: {showRoi ? 'ON' : 'OFF'}
          </button>

          {/* Reload Stream Button */}
          <button
            onClick={handleRefresh}
            className="p-2 rounded-xl bg-gray-800/80 border border-gray-700 text-gray-400 hover:text-white hover:bg-gray-700 transition-colors"
            title="Reload Video Stream"
          >
            <RefreshCw className="h-4 w-4" />
          </button>
        </div>
      </div>

      {/* --------------------------------------------------------------------- */}
      {/* 2. Video Viewport & Overlays */}
      {/* --------------------------------------------------------------------- */}
      <div className="relative w-full aspect-[4/3] rounded-2xl overflow-hidden border border-gray-800 bg-black flex items-center justify-center shadow-2xl group">
        {!streamError ? (
          <img
            key={`${refreshKey}-${isAnnotated}`}
            src={activeStreamUrl}
            alt="Live Forklift Video Feed"
            onError={() => setStreamError(true)}
            className="w-full h-full object-cover transition-opacity duration-300"
          />
        ) : (
          <div className="flex flex-col items-center justify-center gap-3 text-center p-8 text-gray-400">
            <Video className="h-12 w-12 text-gray-600 animate-pulse" />
            <p className="text-base font-semibold text-gray-200">
              Camera Stream Waiting for Connection
            </p>
            <p className="text-xs text-gray-500 max-w-sm leading-relaxed">
              Power on your ESP32-CAM. It will automatically register on boot, or enter its IP address below.
            </p>
            <button
              onClick={handleRefresh}
              className="mt-2 px-4 py-2 rounded-xl bg-blue-600 text-white text-xs font-semibold hover:bg-blue-500 transition-colors shadow-lg shadow-blue-600/20"
            >
              Retry Video Stream
            </button>
          </div>
        )}

        {/* Paper 3: Region of Interest (ROI) Pallet Mask Visual Guide */}
        {showRoi && (
          <div
            className="absolute pointer-events-none border-2 border-emerald-400/90 bg-emerald-500/10 rounded-xl flex flex-col justify-between p-2.5 shadow-lg shadow-emerald-500/5 transition-all"
            style={{
              top: '35%',
              left: '5%',
              width: '90%',
              height: '60%',
            }}
          >
            <div className="flex items-center justify-between text-[11px] font-mono text-emerald-300 font-bold bg-black/75 px-2.5 py-1 rounded-lg backdrop-blur-sm self-start border border-emerald-500/30">
              <span className="flex items-center gap-1.5">
                <Crosshair className="h-3 w-3 text-emerald-400" />
                ACTIVE FORK ROI (PAPER 3)
              </span>
            </div>

            <div className="text-[10px] font-mono text-emerald-300 bg-black/75 px-2 py-0.5 rounded-lg self-end border border-emerald-500/20">
              Bounding Zone [Y: 35-95%, X: 5-95%]
            </div>
          </div>
        )}

        {/* Top-Left: Load State Machine Status */}
        <div className="absolute top-3 left-3 bg-gray-900/90 backdrop-blur-md border border-gray-700/80 rounded-xl px-3 py-2 flex items-center gap-2.5 shadow-xl">
          <div
            className={`h-7 w-7 rounded-lg flex items-center justify-center ${
              loadedSku
                ? 'bg-amber-500/20 text-amber-400 border border-amber-500/40'
                : 'bg-gray-800 text-gray-400'
            }`}
          >
            <Box className="h-4 w-4" />
          </div>
          <div>
            <span className="text-[10px] text-gray-400 font-medium block">
              M/N-K Load State
            </span>
            <span className="text-xs font-bold font-mono text-white flex items-center gap-1">
              {loadedSku ? (
                <>
                  <span className="text-amber-400">LOADED:</span> {loadedSku}
                </>
              ) : (
                <>
                  <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
                  <span className="text-gray-300">FORKS EMPTY (UNLOADED)</span>
                </>
              )}
            </span>
          </div>
        </div>

        {/* Top-Right: Detections Badge */}
        <div className="absolute top-3 right-3 bg-gray-900/90 backdrop-blur-md border border-gray-700/80 rounded-xl px-2.5 py-1.5 flex items-center gap-2 shadow-xl">
          <Layers className="h-3.5 w-3.5 text-blue-400" />
          <span className="text-xs font-mono font-bold text-white">
            {detections.length} {detections.length === 1 ? 'Object' : 'Objects'}
          </span>
        </div>

        {/* Bottom-Right: Model Watermark */}
        <div className="absolute bottom-3 right-3 bg-black/80 backdrop-blur-md px-2.5 py-1 rounded-lg text-[10px] font-mono text-gray-300 border border-white/10 flex items-center gap-1.5">
          <span className="h-1.5 w-1.5 rounded-full bg-rose-500 animate-pulse" />
          <span>YOLOv8 • {cameraStatus?.model_name || 'my_model.pt'}</span>
        </div>
      </div>

      {/* --------------------------------------------------------------------- */}
      {/* 3. ESP32-CAM Quick Connect & Target Settings */}
      {/* --------------------------------------------------------------------- */}
      <div className="bg-gray-900/60 p-3.5 rounded-2xl border border-gray-800 flex flex-col md:flex-row items-center justify-between gap-3 text-xs">
        <div className="flex items-center gap-2.5 text-gray-300 w-full md:w-auto">
          <Wifi className="h-4 w-4 text-blue-400 shrink-0" />
          <div>
            <span className="text-gray-400">Stream Source: </span>
            <span className="font-mono text-white font-semibold">
              {cameraStatus?.stream_url || 'http://192.168.1.100:80/'}
            </span>
            {cameraStatus?.last_frame_seconds_ago !== null && cameraStatus?.last_frame_seconds_ago !== undefined && (
              <span className="text-gray-500 ml-2">
                (Last frame: {cameraStatus.last_frame_seconds_ago}s ago)
              </span>
            )}
          </div>
        </div>

        <form onSubmit={handleConnectCamera} className="flex items-center gap-2 w-full md:w-auto">
          <input
            type="text"
            placeholder="Enter ESP32 IP (e.g. 192.168.1.85)"
            value={customIp}
            onChange={(e) => setCustomIp(e.target.value)}
            className="bg-gray-950 border border-gray-700 rounded-xl px-3 py-1.5 text-xs text-white placeholder-gray-500 focus:outline-none focus:border-blue-500 w-full md:w-56 font-mono"
          />
          <button
            type="submit"
            disabled={isConnecting || !customIp.trim()}
            className="px-3 py-1.5 rounded-xl bg-blue-600 text-white font-semibold hover:bg-blue-500 transition-colors disabled:opacity-50 disabled:cursor-not-allowed shrink-0 flex items-center gap-1"
          >
            {isConnecting ? 'Linking...' : 'Connect'}
            <ArrowRight className="h-3 w-3" />
          </button>
        </form>
      </div>

      {connectMessage && (
        <div className="text-xs font-mono px-3 py-1.5 rounded-lg bg-blue-950/40 border border-blue-800 text-blue-300">
          {connectMessage}
        </div>
      )}

      {/* --------------------------------------------------------------------- */}
      {/* 4. Live Detected Objects Telemetry Panel */}
      {/* --------------------------------------------------------------------- */}
      <div className="glass-panel rounded-2xl p-4 border border-gray-800">
        <div className="flex items-center justify-between mb-3">
          <div className="flex items-center gap-2">
            <Crosshair className="h-4 w-4 text-emerald-400" />
            <h4 className="font-['Outfit'] font-bold text-sm text-white">
              Live Detected Inventory Objects
            </h4>
            <span className="text-xs font-mono font-bold px-2 py-0.5 rounded-full bg-emerald-500/20 text-emerald-400">
              {detections.length} Active
            </span>
          </div>

          {/* Supported Class Pills Legend */}
          <div className="hidden sm:flex items-center gap-1.5 text-[10px] font-mono">
            <span className="text-gray-500 mr-1">Classes:</span>
            {['black_box', 'blue_box', 'bottle', 'ponds', 'red_box'].map((c) => (
              <span
                key={c}
                className={`px-1.5 py-0.5 rounded border font-medium ${getClassBadgeStyle(c)}`}
              >
                {c}
              </span>
            ))}
          </div>
        </div>

        {/* Detections List */}
        {detections.length === 0 ? (
          <div className="p-6 rounded-xl bg-gray-900/40 border border-gray-800/80 text-center flex flex-col items-center justify-center gap-2">
            <Box className="h-8 w-8 text-gray-600 animate-pulse" />
            <p className="text-xs text-gray-400 font-medium">
              No objects currently detected in camera view
            </p>
            <p className="text-[11px] text-gray-500 max-w-sm">
              Place a supported item (<span className="text-gray-300">black_box, blue_box, bottle, ponds, red_box</span>) in front of the ESP32-CAM mast to view live detections.
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
            {detections.map((det, idx) => {
              const confPct = Math.round(det.confidence * 100);
              return (
                <div
                  key={`${det.class_name}-${idx}`}
                  className="p-3 rounded-xl bg-gray-900/80 border border-gray-800 hover:border-gray-700 transition-colors flex flex-col gap-2"
                >
                  <div className="flex items-center justify-between">
                    <span
                      className={`text-xs font-mono font-bold px-2 py-0.5 rounded-lg border ${getClassBadgeStyle(
                        det.class_name
                      )}`}
                    >
                      {det.class_name}
                    </span>

                    <span
                      className={`text-[10px] font-mono px-2 py-0.5 rounded-full font-bold flex items-center gap-1 ${
                        det.is_in_fork_roi
                          ? 'bg-emerald-500/20 text-emerald-400 border border-emerald-500/40'
                          : 'bg-gray-800 text-gray-400 border border-gray-700'
                      }`}
                    >
                      {det.is_in_fork_roi ? (
                        <>
                          <CheckCircle2 className="h-3 w-3 text-emerald-400" />
                          IN FORK ROI
                        </>
                      ) : (
                        'BACKGROUND'
                      )}
                    </span>
                  </div>

                  {/* Confidence Meter Bar */}
                  <div>
                    <div className="flex items-center justify-between text-[11px] mb-1 font-mono">
                      <span className="text-gray-400">Confidence</span>
                      <span className="font-bold text-white">{confPct}%</span>
                    </div>
                    <div className="w-full bg-gray-800 h-1.5 rounded-full overflow-hidden">
                      <div
                        className={`h-full rounded-full transition-all duration-300 ${
                          confPct >= 80
                            ? 'bg-emerald-400'
                            : confPct >= 50
                            ? 'bg-blue-400'
                            : 'bg-amber-400'
                        }`}
                        style={{ width: `${confPct}%` }}
                      />
                    </div>
                  </div>

                  {/* Bounding Box Metrics */}
                  <div className="flex items-center justify-between text-[10px] font-mono text-gray-500 pt-1 border-t border-gray-800/80">
                    <span>
                      Box: {det.bbox[2]}×{det.bbox[3]}px
                    </span>
                    <span>
                      Center: ({det.center[0]}, {det.center[1]})
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
};
