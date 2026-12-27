import axios from 'axios';

// In development Vite proxies /api to the local backend. In production the backend lives on
// Render; VITE_API_URL can point a build at a different backend.
export const API_BASE = import.meta.env.DEV
  ? ''
  : (import.meta.env.VITE_API_URL || 'https://datalens-ai-oyt0.onrender.com').replace(/\/$/, '');

// Fired when the backend no longer knows our session (expired after 24h, or the server's
// disk was reset on redeploy). AppContext listens and sends the user back to upload.
export const SESSION_EXPIRED_EVENT = 'datalens:session-expired';

const apiClient = axios.create({
  baseURL: API_BASE,
  headers: {
    'Content-Type': 'application/json',
  },
  timeout: 120000,
});

apiClient.interceptors.response.use(
  (response) => response,
  (error) => {
    const detail = error.response?.data?.detail;
    if (error.response?.status === 404 && typeof detail === 'string' && detail.startsWith('Session not found')) {
      window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
    }
    return Promise.reject(error);
  }
);

export const api = {
  /**
   * Uploads a CSV or Excel file.
   * Handles multipart/form-data.
   */
  uploadFile: async (file) => {
    const formData = new FormData();
    formData.append('file', file);
    
    const response = await apiClient.post('/api/upload', formData, {
      headers: {
        'Content-Type': 'multipart/form-data',
      },
    });
    return response.data;
  },

  /**
   * Fetches the dashboard KPIs and chart configuration series.
   */
  getDashboard: async (sessionId) => {
    const response = await apiClient.get(`/api/dashboard/${sessionId}`);
    return response.data;
  },

  /**
   * Fetches the automated AI business insights.
   */
  getInsights: async (sessionId) => {
    const response = await apiClient.get(`/api/dashboard/insights/${sessionId}`);
    return response.data;
  },

  /**
   * Submits a question to the AI, running RAG query processing.
   */
  sendChatMessage: async (sessionId, question) => {
    const response = await apiClient.post('/api/chat', {
      session_id: sessionId,
      question: question,
    });
    return response.data;
  },

  /**
   * Returns the export download link (absolute in production, so it reaches the backend
   * and not the static frontend host).
   */
  getExportUrl: (sessionId, format = 'csv') => {
    return `${API_BASE}/api/export/${encodeURIComponent(sessionId)}?format=${format}`;
  },
};
