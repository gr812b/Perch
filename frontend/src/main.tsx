import React from 'react';
import ReactDOM from 'react-dom/client';
import { MantineProvider } from '@mantine/core';
import '@mantine/core/styles.css';
import './styles.scss';
import App from './App';

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <MantineProvider forceColorScheme="dark" theme={{ primaryColor: "teal", defaultRadius: "sm", fontFamily: "Inter, ui-sans-serif, system-ui, -apple-system, sans-serif", headings: { fontFamily: "Inter, ui-sans-serif, system-ui, -apple-system, sans-serif" } }}><App /></MantineProvider>
  </React.StrictMode>,
);
