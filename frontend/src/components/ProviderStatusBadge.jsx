import React from 'react';
import { Tag, Tooltip } from '@arco-design/web-react';
import { 
  IconCheckCircle, 
  IconCloseCircle, 
  IconWarningCircle, 
  IconClockCircle,
  IconShieldCheck,
} from '@arco-design/web-react/icon';

/**
 * Provider Status Badge Component
 * Displays provider status with color coding and tooltip
 * Used in audit history and provider selection
 */
const ProviderStatusBadge = ({
  status,
  provider,
  latency,
  lastSuccess,
  lastFailure,
}) => {
  // Get status color and icon
  const getStatusInfo = () => {
    switch (status?.toLowerCase()) {
      case 'available':
        return {
          color: 'green',
          icon: <IconCheckCircle />,
          text: 'Available',
        };
      case 'unavailable':
        return {
          color: 'red',
          icon: <IconCloseCircle />,
          text: 'Unavailable',
        };
      case 'degraded':
        return {
          color: 'orange',
          icon: <IconWarningCircle />,
          text: 'Degraded',
        };
      case 'busy':
        return {
          color: 'blue',
          icon: <IconClockCircle />,
          text: 'Busy',
        };
      case 'healthy':
        return {
          color: 'green',
          icon: <IconShieldCheck />,
          text: 'Healthy',
        };
      default:
        return {
          color: 'gray',
          icon: <IconWarningCircle />,
          text: status || 'Unknown',
        };
    }
  };
  
  const statusInfo = getStatusInfo();
  
  // Format last success/failure time
  const formatLastTime = (timeStr) => {
    if (!timeStr) return 'never';
    const time = new Date(timeStr);
    const now = new Date();
    const diffMs = now - time;
    const diffMins = Math.floor(diffMs / 60000);
    
    if (diffMins < 1) return 'just now';
    if (diffMins < 60) return `${diffMins}m ago`;
    if (diffMins < 1440) return `${Math.floor(diffMins / 60)}h ago`;
    return `${Math.floor(diffMins / 1440)}d ago`;
  };
  
  // Build tooltip content
  const tooltipContent = (
    <div>
      <div><strong>Provider:</strong> {provider || 'Unknown'}</div>
      <div><strong>Status:</strong> {statusInfo.text}</div>
      {latency && <div><strong>Latency:</strong> {latency}ms</div>}
      {lastSuccess && (
        <div><strong>Last Success:</strong> {formatLastTime(lastSuccess)}</div>
      )}
      {lastFailure && (
        <div>
          <strong>Last Failure:</strong> {formatLastTime(lastFailure)}
        </div>
      )}
    </div>
  );
  
  return (
    <Tooltip content={tooltipContent}>
      <Tag 
        color={statusInfo.color} 
        icon={statusInfo.icon}
        size="default"
        style={{ cursor: 'pointer' }}
      >
        {provider || statusInfo.text}
      </Tag>
    </Tooltip>
  );
};

export default ProviderStatusBadge;
