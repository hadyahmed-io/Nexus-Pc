export type PowerState =
  | 'ONLINE_AWAKE'
  | 'SLEEPING'
  | 'HIBERNATING'
  | 'SHUTTING_DOWN'
  | 'RESTARTING'
  | 'POWERED_OFF_WOL_READY'
  | 'UNREACHABLE';

export type ConnectionMode = 'LOCAL_LAN' | 'REMOTE_RELAY' | 'VPN_MESH' | 'OFFLINE';

export interface DevicePermissions {
  power_control: boolean;
  remote_desktop: boolean;
  input_control: boolean;
  app_launcher: boolean;
  media_control: boolean;
  system_monitor: boolean;
  file_transfer: boolean;
}

export interface PairedDevice {
  device_id: string;
  device_name: string;
  platform: string;
  paired_at: string;
  last_seen: string;
  ip_address: string;
  permissions: DevicePermissions;
  is_online?: boolean;
}

export interface PowerStatusInfo {
  power_state: PowerState;
  last_intended_action: string | null;
  last_intended_timestamp: string | null;
  shutdown_scheduled: boolean;
  shutdown_remaining_seconds: number;
  shutdown_reason: string | null;
  hibernation_supported: boolean;
  sleep_supported: boolean;
  battery: {
    present: boolean;
    percent: number | null;
    power_plugged: boolean | null;
    secs_left: number | null;
  };
}

export interface WoLAdapterInfo {
  name: string;
  description: string;
  mac_address: string;
  ipv4_address: string;
  subnet_mask: string;
  broadcast_address: string;
  is_physical: boolean;
  is_ethernet: boolean;
  is_wifi: boolean;
  status: string;
  wol_magic_packet_enabled: boolean | string;
  device_wake_enabled: boolean;
  supports_wol: boolean;
  notes: string[];
}

export interface WoLDiagnostics {
  overall_ready: boolean;
  primary_mac: string;
  primary_ip: string;
  broadcast_ip: string;
  udp_ports: number[];
  fast_startup_enabled: boolean | null;
  adapters: WoLAdapterInfo[];
  bios_checklist: {
    setting: string;
    recommended: string;
    description: string;
  }[];
  limitations_and_alternatives: string[];
  diagnostic_listener_port: number;
  last_magic_packet_received_at: string | null;
}

export interface SystemMetrics {
  computer_name: string;
  os_name: string;
  os_version: string;
  os_build: string;
  architecture: string;
  cpu_model: string;
  cpu_cores_physical: number;
  cpu_cores_logical: number;
  cpu_usage_percent: number;
  cpu_per_core: number[];
  cpu_freq_mhz: number;
  ram_total_gb: number;
  ram_used_gb: number;
  ram_available_gb: number;
  ram_percent: number;
  disks: {
    device: string;
    mountpoint: string;
    fstype: string;
    total_gb: number;
    used_gb: number;
    free_gb: number;
    percent: number;
  }[];
  gpus: {
    name: string;
    vram_mb: number;
    driver_version: string;
    load_percent?: number;
  }[];
  network: {
    is_connected: boolean;
    primary_ip: string;
    vpn_detected: boolean;
    vpn_interface: string | null;
    bytes_sent_mb: number;
    bytes_recv_mb: number;
    upload_kbps: number;
    download_kbps: number;
  };
  uptime_seconds: number;
  uptime_formatted: string;
  battery: {
    present: boolean;
    percent: number | null;
    power_plugged: boolean | null;
    secs_left: number | null;
  };
  timestamp: string;
}

export interface DiscoveredApp {
  app_id: string;
  name: string;
  category: string;
  path: string;
  is_favorite: boolean;
  is_running: boolean;
  last_launched: string | null;
  window_hwnd?: number;
  window_title?: string;
}

export interface MediaAudioState {
  volume_percent: number;
  is_muted: boolean;
  active_media_title: string;
  active_media_app: string;
  is_playing_estimated: boolean;
  output_devices: {
    id: string;
    name: string;
    is_default: boolean;
    state: string;
  }[];
  app_sessions: {
    pid: number;
    name: string;
    volume_percent: number;
    is_muted: boolean;
  }[];
}

export interface SharedFolderItem {
  folder_id: string;
  alias: string;
  path: string;
  writable: boolean;
  exists: boolean;
}

export interface FileEntry {
  name: string;
  rel_path: string;
  is_dir: boolean;
  size_bytes: number;
  modified_at: string;
  extension: string;
}
