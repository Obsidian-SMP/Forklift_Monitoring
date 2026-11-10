// ==============================================================================
// File: src/services/api.ts
// Description: Centralized REST API Service for Warehouse IoT System.
// Purpose: Provides unified HTTP interfaces for all dashboard pages, supporting
//          both Revised and Legacy component contracts, including Forklifts,
//          Zones, Inventory, Camera Relay, Observability Logs, DHT Sensors, and RSSI.
// ==============================================================================

import {
  ForkliftRecord,
  WarehouseZone,
  InventoryItem,
  InventoryTransaction,
  SafetyAlert,
  LogEntry,
  GatewayNode,
  CameraStatusResponse,
} from '../types';

export const API_BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:5000/api';

// Generic fetch wrapper with graceful error recovery
async function apiCall<T>(endpoint: string, options?: RequestInit): Promise<T> {
  try {
    const url = `${API_BASE_URL}${endpoint}`;
    const response = await fetch(url, {
      headers: {
        'Content-Type': 'application/json',
        ...options?.headers,
      },
      ...options,
    });

    if (!response.ok) {
      if (response.status === 404 && endpoint.includes('/position/latest')) {
        const emptyData = endpoint.includes('/history')
          ? { positions: [] }
          : { message: 'No position data available', position: null };
        return emptyData as T;
      }
      throw new Error(`API Error: ${response.status} ${response.statusText}`);
    }

    const data = await response.json();
    return data;
  } catch (error) {
    console.error(`❌ Failed to fetch ${endpoint}:`, error);
    throw error;
  }
}

// ==============================================================================
// 1. Revised Dashboard API Client
// ==============================================================================
export const api = {
  // Forklifts
  async getForklifts(): Promise<ForkliftRecord[]> {
    const res = await fetch(`${API_BASE_URL}/forklifts`);
    if (!res.ok) throw new Error(`Failed to fetch forklifts: ${res.statusText}`);
    const data = await res.json();
    return data.forklifts || [];
  },

  async updateForkliftStatus(forkliftId: string, status: string, loadedSku?: string | null) {
    const res = await fetch(`${API_BASE_URL}/forklifts/${forkliftId}/status`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ status, loaded_sku: loadedSku }),
    });
    if (!res.ok) throw new Error('Failed to update forklift status');
    return res.json();
  },

  async getForkliftHistory(forkliftId: string, limit = 100) {
    const res = await fetch(`${API_BASE_URL}/forklifts/${forkliftId}/history?limit=${limit}`);
    if (!res.ok) throw new Error('Failed to fetch forklift trail');
    return res.json();
  },

  // Warehouse Zones
  async getZones(): Promise<WarehouseZone[]> {
    const res = await fetch(`${API_BASE_URL}/zones`);
    if (!res.ok) throw new Error(`Failed to fetch zones: ${res.statusText}`);
    const data = await res.json();
    return data.zones || [];
  },

  async createZone(zoneData: Partial<WarehouseZone>): Promise<WarehouseZone> {
    const res = await fetch(`${API_BASE_URL}/zones`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(zoneData),
    });
    if (!res.ok) throw new Error(`Failed to create zone: ${res.statusText}`);
    const data = await res.json();
    return data.zone;
  },

  async updateZone(zoneId: string, zoneData: Partial<WarehouseZone>): Promise<WarehouseZone> {
    const res = await fetch(`${API_BASE_URL}/zones/${zoneId}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(zoneData),
    });
    if (!res.ok) throw new Error(`Failed to update zone: ${res.statusText}`);
    const data = await res.json();
    return data.zone;
  },

  async deleteZone(zoneId: string, hard = false): Promise<void> {
    const res = await fetch(`${API_BASE_URL}/zones/${zoneId}?hard=${hard}`, {
      method: 'DELETE',
    });
    if (!res.ok) throw new Error(`Failed to delete zone: ${res.statusText}`);
  },

  // Inventory
  async getInventory(status?: string, search?: string): Promise<InventoryItem[]> {
    let url = `${API_BASE_URL}/inventory?`;
    if (status) url += `status=${encodeURIComponent(status)}&`;
    if (search) url += `search=${encodeURIComponent(search)}&`;
    const res = await fetch(url);
    if (!res.ok) throw new Error('Failed to fetch inventory');
    const data = await res.json();
    return data.inventory || [];
  },

  async getTransactions(limit = 50): Promise<InventoryTransaction[]> {
    const res = await fetch(`${API_BASE_URL}/inventory/transactions?limit=${limit}`);
    if (!res.ok) throw new Error('Failed to fetch inventory transactions');
    const data = await res.json();
    return data.transactions || [];
  },

  // Safety Alerts
  async getAlerts(unackOnly = false, limit = 50): Promise<SafetyAlert[]> {
    const res = await fetch(`${API_BASE_URL}/alerts?unack_only=${unackOnly}&limit=${limit}`);
    if (!res.ok) throw new Error('Failed to fetch safety alerts');
    const data = await res.json();
    return data.alerts || [];
  },

  async acknowledgeAlert(alertId: string): Promise<SafetyAlert> {
    const res = await fetch(`${API_BASE_URL}/alerts/${alertId}/ack`, {
      method: 'POST',
    });
    if (!res.ok) throw new Error('Failed to acknowledge alert');
    const data = await res.json();
    return data.alert;
  },

  // Observability & System Logs
  async getLogs(level?: string, search?: string, limit = 200): Promise<{ logs: LogEntry[]; total_in_buffer: number }> {
    let url = `${API_BASE_URL}/logs?limit=${limit}&`;
    if (level) url += `level=${encodeURIComponent(level)}&`;
    if (search) url += `search=${encodeURIComponent(search)}&`;
    const res = await fetch(url);
    if (!res.ok) throw new Error('Failed to fetch logs');
    return res.json();
  },

  async clearLogs(): Promise<void> {
    const res = await fetch(`${API_BASE_URL}/logs/clear`, { method: 'POST' });
    if (!res.ok) throw new Error('Failed to clear logs');
  },

  // Gateways
  async getGateways(): Promise<GatewayNode[]> {
    const res = await fetch(`${API_BASE_URL}/gateways`);
    if (!res.ok) throw new Error('Failed to fetch gateways');
    const data = await res.json();
    return data.gateways || [];
  },

  async getRoomDimensions(): Promise<{ width: number; length: number }> {
    const res = await fetch(`${API_BASE_URL}/gateways/room`);
    if (!res.ok) return { width: 5.0, length: 5.0 };
    return res.json();
  },

  // Camera Relay
  async getCameraStatus(): Promise<CameraStatusResponse> {
    const res = await fetch(`${API_BASE_URL}/camera/status`);
    if (!res.ok) throw new Error('Failed to fetch camera status');
    return res.json();
  },

  async registerCamera(ip: string): Promise<{ status: string; stream_url: string }> {
    const res = await fetch(`${API_BASE_URL}/camera/register`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ip }),
    });
    if (!res.ok) throw new Error('Failed to register camera IP');
    return res.json();
  },
};

// ==============================================================================
// 2. Legacy apiService (Used by original multi-page components)
// ==============================================================================
export const apiService = {
  getHealth: () => apiCall<{ status: string; timestamp: string }>('/health'),
  getApiHealth: () => apiCall<{ status: string; api: string }>('/health'),

  setupGateways: () =>
    apiCall<{
      status: string;
      message: string;
      gateways: GatewayData[];
    }>('/rssi/setup'),

  getGateways: () =>
    apiCall<{
      count: number;
      gateways: GatewayData[];
    }>('/rssi/gateways'),

  getGateway: (gatewayId: string) => apiCall<GatewayData>(`/rssi/gateways/${gatewayId}`),

  updateGateway: (gatewayId: string, data: Partial<GatewayData>) =>
    apiCall<GatewayData>(`/rssi/gateways/${gatewayId}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    }),

  addOrUpdateGateway: (name: string, location_x: number, location_y: number, location_z = 0) =>
    apiCall<{
      status: string;
      message: string;
      gateway: GatewayData;
    }>('/rssi/gateways/add', {
      method: 'POST',
      body: JSON.stringify({
        name,
        location_x,
        location_y,
        location_z,
      }),
    }),

  deleteGateway: (gatewayId: string) =>
    apiCall<{ status: string; message: string }>(`/rssi/gateways/${gatewayId}`, {
      method: 'DELETE',
    }),

  getRoomDimensions: () =>
    apiCall<{ room: { width: number; length: number } }>('/gateways/room'),

  autoLayoutGateways: (data?: { shape?: string; width?: number; length?: number; apply?: boolean }) =>
    apiCall<{
      status: string;
      shape?: string;
      layout: Array<{ gateway_id: string; x: number; y: number; z: number }>;
    }>('/gateways/auto-layout', {
      method: 'POST',
      body: JSON.stringify(data || { shape: 'auto', apply: true }),
    }),

  calibrateGateway: (
    gatewayId: string,
    data: {
      tx_power?: number | null;
      path_loss_n?: number | null;
      noise_sigma?: number | null;
      reset?: boolean;
      samples?: Array<{ distance: number; rssi: number }>;
    }
  ) =>
    apiCall<{
      status: string;
      gateway: GatewayData;
      fit_summary?: {
        samples_used: number;
        tx_power_1m: number;
        path_loss_n: number;
        noise_sigma: number;
      };
    }>(`/gateways/${gatewayId}/calibrate`, {
      method: 'POST',
      body: JSON.stringify(data),
    }),

  getAllGateways: () =>
    apiCall<{
      status: string;
      count: number;
      gateways: GatewayData[];
    }>('/rssi/gateways/list'),

  getRSSIHistory: (limit = 100) =>
    apiCall<{
      count: number;
      readings: RSSIReading[];
    }>(`/rssi/history?limit=${limit}`),

  submitRSSI: (gatewayId: string, rssi: number, forkliftId = 'forklift_001') =>
    apiCall<{
      status: string;
      message: string;
      rssi_record: RSSIReading;
      position?: PositionData;
    }>('/rssi', {
      method: 'POST',
      body: JSON.stringify({
        gateway_id: gatewayId,
        rssi,
        forklift_id: forkliftId,
      }),
    }),

  getLatestPosition: () =>
    apiCall<{
      message: string;
      position?: PositionData;
    }>('/rssi/position/latest'),

  getPositionAccuracy: () =>
    apiCall<{
      message: string;
      position?: PositionData & { accuracy: number };
    }>('/rssi/position/latest'),

  getForklifts: () =>
    apiCall<{
      count: number;
      forklifts: ForkliftData[];
    }>('/forklift'),

  getForklift: (id: string) => apiCall<ForkliftData>(`/forklift/${id}`),

  getForkliftLocation: (id: string) => apiCall<any>(`/forklift/${id}/location/current`),

  getForkliftLocationTrack: (id: string, hours = 8) =>
    apiCall<{
      forklift_id: string;
      count: number;
      track: any[];
    }>(`/forklift/${id}/location/track?hours=${hours}`),

  getForkliftVibration: (id: string) => apiCall<any>(`/forklift/${id}/vibration/current`),
};

// ==============================================================================
// 3. Environmental & DHT Sensor Client
// ==============================================================================
export const dhtService = {
  async getTemperature(): Promise<{ temperature: number; unit: string; timestamp: string }> {
    return apiCall<{ temperature: number; unit: string; timestamp: string }>('/dht/temperature');
  },

  async getHumidity(): Promise<{ humidity: number; unit: string; timestamp: string }> {
    return apiCall<{ humidity: number; unit: string; timestamp: string }>('/dht/humidity');
  },

  async getDHTReading(): Promise<{
    temperature: number | null;
    humidity: number | null;
    timestamp: string | null;
    status?: string;
    source?: string;
    note?: string;
  }> {
    return apiCall('/dht/reading');
  },

  async getEnvironmentCurrent(): Promise<any> {
    return apiCall('/sensors/environment/current');
  },

  async getEnvironmentHistory(hours = 24): Promise<any> {
    return apiCall(`/sensors/environment/history?hours=${hours}`);
  },

  async getEnvironmentStats(hours = 24): Promise<any> {
    return apiCall(`/sensors/environment/stats?hours=${hours}`);
  },

  async getCameraForklifts(): Promise<{ forklifts: any[] }> {
    return apiCall('/camera/forklifts');
  },

  async getCameraStatus(forkliftId: string): Promise<any> {
    return apiCall(`/camera/${forkliftId}/status`);
  },

  getCameraLatestImageUrl(forkliftId: string): string {
    return `${API_BASE_URL}/camera/${forkliftId}/latest?t=${Date.now()}`;
  },

  getCameraStreamUrl(forkliftId: string): string {
    return `${API_BASE_URL}/camera/${forkliftId}/stream`;
  },
};

// ==============================================================================
// Type Definitions
// ==============================================================================
export interface GatewayData {
  id?: number;
  gateway_id: string;
  name: string;
  location: {
    x: number;
    y: number;
    z: number;
  };
  is_active: boolean;
  last_seen?: string;
  created_at?: string;
}

export interface RSSIReading {
  id: number;
  gateway_id: string;
  forklift_id: string;
  rssi: number;
  timestamp: string;
}

export interface PositionData {
  forklift_id?: string;
  x: number;
  y: number;
  z: number;
  accuracy?: number;
  timestamp?: string;
  gateway_count?: number;
  method?: string;
  velocity_x?: number;
  velocity_y?: number;
  speed?: number;
  average_rssi?: number;
}

export interface ForkliftData {
  forklift_id: string;
  status: string;
  battery_level: number;
  last_location?: {
    x: number;
    y: number;
    z: number;
  };
  created_at?: string;
  updated_at?: string;
}

export default apiService;
