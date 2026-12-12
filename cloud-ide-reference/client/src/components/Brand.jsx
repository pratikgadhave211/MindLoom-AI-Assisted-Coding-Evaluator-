import React from 'react';
import sunflower from '../assets/mindloom-sunflower.png';

export default function Brand() {
  return <span className="brand" aria-label="MindLoom">
    <img className="brand-mark" src={sunflower} alt="" />
    <span className="brand-divider" aria-hidden="true" />
    <span className="brand-name">Mi<span className="brand-accent">N</span>dLoom</span>
  </span>;
}
