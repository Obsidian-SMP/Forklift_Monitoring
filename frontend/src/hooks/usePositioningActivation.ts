import { useEffect } from 'react';
import apiService from '@/services/api';

const POSITIONING_HEARTBEAT_MS = 20_000;

export function usePositioningActivation(): void {
  useEffect(() => {
    const clientId = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
    const refreshLease = () => {
      apiService.activatePositioning(clientId).catch((error) => {
        console.error('Failed to activate position tracking:', error);
      });
    };

    refreshLease();
    const interval = window.setInterval(refreshLease, POSITIONING_HEARTBEAT_MS);

    return () => {
      window.clearInterval(interval);
      apiService.deactivatePositioning(clientId).catch((error) => {
        console.error('Failed to release position tracking:', error);
      });
    };
  }, []);
}
