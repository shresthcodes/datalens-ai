import React, { createContext, useState, useEffect } from 'react';
import { SESSION_EXPIRED_EVENT } from '../services/api';

export const AppContext = createContext();

export const AppProvider = ({ children }) => {
  // Session details
  const [sessionId, setSessionIdState] = useState(() => {
    return localStorage.getItem('datalens_session_id') || null;
  });
  
  const [uploadedFile, setUploadedFileState] = useState(() => {
    const saved = localStorage.getItem('datalens_uploaded_file');
    return saved ? JSON.parse(saved) : null;
  });

  // Theme settings (defaults to 'dark' for premium analytics visual styling)
  const [theme, setTheme] = useState(() => {
    return localStorage.getItem('theme') || 'dark';
  });

  // Current sub-navigation page tab
  const [activeTab, setActiveTab] = useState('dashboard');

  // Message shown on the upload screen when an old session was cleared
  const [sessionNotice, setSessionNotice] = useState(null);

  const setSessionId = (id) => {
    if (id) {
      localStorage.setItem('datalens_session_id', id);
    } else {
      localStorage.removeItem('datalens_session_id');
    }
    setSessionIdState(id);
  };

  const setUploadedFile = (fileData) => {
    if (fileData) {
      localStorage.setItem('datalens_uploaded_file', JSON.stringify(fileData));
    } else {
      localStorage.removeItem('datalens_uploaded_file');
    }
    setUploadedFileState(fileData);
  };

  // Sync theme classes on change
  useEffect(() => {
    const root = window.document.documentElement;
    if (theme === 'dark') {
      root.classList.add('dark');
      root.style.colorScheme = 'dark';
    } else {
      root.classList.remove('dark');
      root.style.colorScheme = 'light';
    }
    localStorage.setItem('theme', theme);
  }, [theme]);

  // The backend forgot this session (expired or server reset): drop it and ask for a fresh upload
  useEffect(() => {
    const onExpired = () => {
      const oldId = localStorage.getItem('datalens_session_id');
      if (oldId) localStorage.removeItem(`datalens_chat_history_${oldId}`);
      setSessionId(null);
      setUploadedFile(null);
      setActiveTab('dashboard');
      setSessionNotice('Your previous session has expired. Please upload your file again to continue.');
    };
    window.addEventListener(SESSION_EXPIRED_EVENT, onExpired);
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, onExpired);
  }, []);

  const toggleTheme = () => {
    setTheme((prev) => (prev === 'dark' ? 'light' : 'dark'));
  };

  // Clear session to upload new data files
  const resetSession = () => {
    setSessionId(null);
    setUploadedFile(null);
    setActiveTab('dashboard');
  };

  return (
    <AppContext.Provider
      value={{
        sessionId,
        setSessionId,
        uploadedFile,
        setUploadedFile,
        theme,
        toggleTheme,
        activeTab,
        setActiveTab,
        resetSession,
        sessionNotice,
        setSessionNotice,
      }}
    >
      {children}
    </AppContext.Provider>
  );
};
