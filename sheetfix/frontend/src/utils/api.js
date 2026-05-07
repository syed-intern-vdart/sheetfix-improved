import axios from 'axios';

const BASE = '/api';
const api = axios.create({ baseURL: BASE });

api.interceptors.request.use(cfg => {
  const token = localStorage.getItem('access');
  if (token) cfg.headers.Authorization = `Bearer ${token}`;
  return cfg;
});

api.interceptors.response.use(r => r, async err => {
  const orig = err.config;
  if (err.response?.status === 401 && !orig._retry) {
    orig._retry = true;
    try {
      const refresh = localStorage.getItem('refresh');
      const { data } = await axios.post('/api/auth/token/refresh/', { refresh });
      localStorage.setItem('access', data.access);
      orig.headers.Authorization = `Bearer ${data.access}`;
      return api(orig);
    } catch {
      localStorage.clear();
      window.location.href = '/login';
    }
  }
  return Promise.reject(err);
});

export default api;
