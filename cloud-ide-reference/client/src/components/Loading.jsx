import React from 'react';
import './loading.css';

export default function Loading({ message = 'Getting things ready…', fullPage = false }) {
  return <div className={`mindloom-loading${fullPage ? ' mindloom-loading-page' : ''}`} role="status" aria-live="polite">
    <span className="mindloom-loading-mark" aria-hidden="true" />
    <span>{message}</span>
    <div className="mindloom-loading-skeleton" aria-hidden="true"><i /><i /><i /></div>
  </div>;
}
