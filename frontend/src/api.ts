import { EffectToggles, ImageAnalysis, AudioFeatures, AudioMetrics, GenerateSettings, GenerationStatus, SavedEffectPreset, DropAnalysis } from './types';

const API_BASE = '/api';

// ============================================================================
// Session Management
// ============================================================================

export async function createSession(): Promise<{ session_id: string }> {
  const res = await fetch(`${API_BASE}/session/create`, { method: 'POST' });
  if (!res.ok) throw new Error('Failed to create session');
  return res.json();
}

// ============================================================================
// Upload Endpoints
// ============================================================================

export async function uploadImage(sessionId: string, file: File): Promise<{ path: string }> {
  const formData = new FormData();
  formData.append('file', file);
  
  const res = await fetch(`${API_BASE}/upload/image/${sessionId}`, {
    method: 'POST',
    body: formData,
  });
  
  if (!res.ok) {
    const error = await res.json();
    throw new Error(error.detail || 'Failed to upload image');
  }
  return res.json();
}

export async function uploadAudio(sessionId: string, file: File): Promise<{ path: string; duration: number; drop_analysis: DropAnalysis }> {
  const formData = new FormData();
  formData.append('file', file);
  
  const res = await fetch(`${API_BASE}/upload/audio/${sessionId}`, {
    method: 'POST',
    body: formData,
  });
  
  if (!res.ok) {
    const error = await res.json();
    throw new Error(error.detail || 'Failed to upload audio');
  }
  return res.json();
}

// ============================================================================
// Audio Endpoints
// ============================================================================

export async function getDropAnalysis(sessionId: string): Promise<DropAnalysis> {
  const res = await fetch(`${API_BASE}/audio/drops/${sessionId}`);
  if (!res.ok) throw new Error('Failed to get drop analysis');
  return res.json();
}

export async function getWaveform(sessionId: string): Promise<{ waveform: [number, number][]; duration: number }> {
  const res = await fetch(`${API_BASE}/audio/waveform/${sessionId}`);
  if (!res.ok) throw new Error('Failed to get waveform');
  return res.json();
}

export async function getAudioAnalysis(sessionId: string): Promise<AudioFeatures> {
  const res = await fetch(`${API_BASE}/audio/analysis/${sessionId}`);
  if (!res.ok) throw new Error('Failed to get audio analysis');
  return res.json();
}

export async function syncSessionSettings(
  sessionId: string,
  settings: Pick<GenerateSettings, 'start_time' | 'end_time' | 'aspect_ratio' | 'effect_toggles'>
): Promise<{ message: string; region_changed: boolean }> {
  const res = await fetch(`${API_BASE}/session/settings/${sessionId}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      start_time: settings.start_time,
      end_time: settings.end_time,
      aspect_ratio: settings.aspect_ratio,
      effect_toggles: settings.effect_toggles,
    }),
  });
  if (!res.ok) {
    const error = await res.json();
    throw new Error(error.detail || 'Failed to sync session settings');
  }
  return res.json();
}

// ============================================================================
// NEW: Image Analysis Endpoints
// ============================================================================

export async function analyzeImage(sessionId: string): Promise<{ 
  message: string; 
  analysis: ImageAnalysis 
}> {
  const res = await fetch(`${API_BASE}/analyze-image/${sessionId}`, {
    method: 'POST',
  });
  
  if (!res.ok) {
    const error = await res.json();
    throw new Error(error.detail || 'Failed to analyze image');
  }
  return res.json();
}

export async function generateParticles(sessionId: string): Promise<{ 
  message: string; 
  path: string 
}> {
  const res = await fetch(`${API_BASE}/generate-particles/${sessionId}`, {
    method: 'POST',
  });
  
  if (!res.ok) {
    const error = await res.json();
    throw new Error(error.detail || 'Failed to generate particles');
  }
  return res.json();
}

export async function autoSuggest(sessionId: string): Promise<{
  message: string;
  effect_toggles: EffectToggles;
  audio_metrics: AudioMetrics;
}> {
  const res = await fetch(`${API_BASE}/auto-suggest/${sessionId}`, {
    method: 'POST',
  });
  
  if (!res.ok) {
    const error = await res.json();
    throw new Error(error.detail || 'Failed to get auto-suggestions');
  }
  return res.json();
}

export async function updateEffectToggles(
  sessionId: string, 
  toggles: EffectToggles
): Promise<{ message: string }> {
  const res = await fetch(`${API_BASE}/effect-toggles/${sessionId}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(toggles),
  });
  
  if (!res.ok) {
    const error = await res.json();
    throw new Error(error.detail || 'Failed to update effect toggles');
  }
  return res.json();
}

// ============================================================================
// Generation Endpoints
// ============================================================================

export async function generateVideo(
  sessionId: string,
  settings: GenerateSettings
): Promise<void> {
  const res = await fetch(`${API_BASE}/generate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      session_id: sessionId,
      start_time: settings.start_time,
      end_time: settings.end_time,
      aspect_ratio: settings.aspect_ratio,
      effect_toggles: settings.effect_toggles,
      resolution_scale: settings.resolution_scale,
      // Legacy support
      motion_intensity: settings.motion_intensity,
      beat_reactivity: settings.beat_reactivity,
      energy_level: settings.energy_level,
    }),
  });
  
  if (!res.ok) {
    const error = await res.json();
    throw new Error(error.detail || 'Failed to start generation');
  }
}

export async function getGenerationStatus(sessionId: string): Promise<GenerationStatus> {
  const res = await fetch(`${API_BASE}/generate/status/${sessionId}`);
  if (!res.ok) throw new Error('Failed to get status');
  return res.json();
}

// ============================================================================
// Export Endpoints
// ============================================================================

export async function exportVideo(
  sessionId: string,
  resolutionScale?: number,
  settings?: Pick<GenerateSettings, 'start_time' | 'end_time' | 'aspect_ratio' | 'effect_toggles'> & {
    aspect_ratios?: string[];
    quality?: 'low' | 'medium' | 'high';
  }
): Promise<{ message: string; session_id: string; aspect_ratios?: string[] }> {
  const res = await fetch(`${API_BASE}/export`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      session_id: sessionId,
      resolution_scale: resolutionScale,
      quality: settings?.quality,
      start_time: settings?.start_time,
      end_time: settings?.end_time,
      aspect_ratio: settings?.aspect_ratio,
      aspect_ratios: settings?.aspect_ratios,
      effect_toggles: settings?.effect_toggles,
    }),
  });

  if (!res.ok) {
    const error = await res.json().catch(() => ({ detail: 'Failed to export' }));
    throw new Error(error.detail || 'Failed to export');
  }
  return res.json();
}

// ============================================================================
// URL Helpers
// ============================================================================

export function getPreviewUrl(sessionId: string): string {
  return `${API_BASE}/outputs/${sessionId}/preview.mp4`;
}

export function getAudioStreamUrl(sessionId: string): string {
  return `${API_BASE}/audio/stream/${sessionId}`;
}

export function getDownloadUrl(sessionId: string, aspectRatio?: string): string {
  const base = `${API_BASE}/download/${sessionId}`;
  if (!aspectRatio) return base;
  return `${base}?aspect_ratio=${encodeURIComponent(aspectRatio)}`;
}

// ============================================================================
// Demo Endpoints
// ============================================================================

export interface DemoEffect {
  key: string;
  name: string;
  description: string;
  category: 'element' | 'particle' | 'style' | 'background';
  explanation: string;
  video_url: string;
}

export interface DemoPreset {
  key: string;
  name: string;
  description: string;
  category: 'mood' | 'genre' | 'combo' | 'intensity' | 'platform' | 'theme';
  explanation: string;
  effects: Record<string, number>; // effect_key -> intensity
  video_url: string;
}

export interface DemoManifest {
  version: string;
  audio_start_time: number;
  duration: number;
  single_effects: DemoEffect[];
  presets: DemoPreset[];
}

export async function getDemoManifest(): Promise<DemoManifest> {
  const res = await fetch(`${API_BASE}/demos/manifest.json`);
  if (!res.ok) {
    if (res.status === 404) {
      throw new Error("Demo videos not generated yet. Run 'python generate_demos.py' in the backend folder.");
    }
    const error = await res.json().catch(() => ({ detail: 'Failed to load demos' }));
    throw new Error(error.detail || 'Failed to load demo manifest');
  }
  return res.json();
}

export function getDemoVideoUrl(effectKey: string): string {
  return `${API_BASE}/demos/${effectKey}.mp4`;
}

// ============================================================================
// Effect Preset Endpoints
// ============================================================================

export async function getEffectPresets(): Promise<{ presets: SavedEffectPreset[] }> {
  const res = await fetch(`${API_BASE}/effect-presets`);
  if (!res.ok) throw new Error('Failed to load effect presets');
  return res.json();
}

export async function createEffectPreset(
  name: string,
  effectToggles: EffectToggles
): Promise<SavedEffectPreset> {
  const res = await fetch(`${API_BASE}/effect-presets`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name, effect_toggles: effectToggles }),
  });
  if (!res.ok) {
    const error = await res.json();
    throw new Error(error.detail || 'Failed to save preset');
  }
  return res.json();
}

export async function updateEffectPreset(
  presetId: string,
  updates: { name?: string; effect_toggles?: EffectToggles }
): Promise<SavedEffectPreset> {
  const res = await fetch(`${API_BASE}/effect-presets/${presetId}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(updates),
  });
  if (!res.ok) {
    const error = await res.json();
    throw new Error(error.detail || 'Failed to update preset');
  }
  return res.json();
}

export async function deleteEffectPreset(presetId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/effect-presets/${presetId}`, {
    method: 'DELETE',
  });
  if (!res.ok) {
    const error = await res.json();
    throw new Error(error.detail || 'Failed to delete preset');
  }
}

// ============================================================================
// Image Transformation Endpoints
// ============================================================================

export interface TransformPreset {
  key: string;
  name: string;
  description: string;
  thumbnail_color: string;
}

export async function getTransformPresets(): Promise<{ presets: TransformPreset[] }> {
  const res = await fetch(`${API_BASE}/transform/presets`);
  if (!res.ok) throw new Error('Failed to get transform presets');
  return res.json();
}

export async function transformImage(
  sessionId: string,
  presetKey: string,
  customPrompt?: string
): Promise<{ message: string; session_id: string; preset: string }> {
  const res = await fetch(`${API_BASE}/transform-image/${sessionId}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      preset_key: presetKey,
      custom_prompt: customPrompt,
    }),
  });
  
  if (!res.ok) {
    const error = await res.json();
    throw new Error(error.detail || 'Failed to start transformation');
  }
  return res.json();
}

export async function getTransformStatus(sessionId: string): Promise<{
  status: 'idle' | 'transforming' | 'complete' | 'error';
  preset: string | null;
  original_image: string | null;
  transformed_image: string | null;
}> {
  const res = await fetch(`${API_BASE}/transform/status/${sessionId}`);
  if (!res.ok) throw new Error('Failed to get transform status');
  return res.json();
}

export function getSessionImageUrl(sessionId: string, imageType: 'original' | 'transformed' | 'current'): string {
  return `${API_BASE}/image/${sessionId}/${imageType}`;
}
