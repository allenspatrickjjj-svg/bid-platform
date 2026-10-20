import React from 'react';
import { Timeline, Card, Tag, Descriptions, Typography, Space } from '@arco-design/web-react';
import { 
  IconClockCircle, 
  IconCheckCircle, 
  IconCloseCircle, 
  IconWarningCircle,
  IconServer,
  IconUser,
  IconPlayCircle,
  IconStopCircle,
  IconShieldCheck,
} from '@arco-design/web-react/icon';
import { useTheme } from '../theme';

const { Text } = Typography;

/**
 * Audit Timeline Component
 * Visualizes execution lifecycle events in chronological order
 * Shows provider history, fallback events, human review, etc.
 */
const AuditTimeline = ({ events, executionId, loading = false }) => {
  const theme = useTheme();
  
  // Get icon based on event type
  const getEventIcon = (eventType) => {
    switch (eventType) {
      case 'EXECUTION_CREATED':
        return <IconClockCircle />;
      case 'EXECUTION_STARTED':
        return <IconPlayCircle />;
      case 'PROVIDER_SELECTED':
        return <IconServer />;
      case 'PROVIDER_FAILED':
        return <IconWarningCircle />;
      case 'FALLBACK_USED':
        return <IconShieldCheck />;
      case 'EXECUTION_COMPLETED':
        return <IconCheckCircle />;
      case 'EXECUTION_FAILED':
        return <IconCloseCircle />;
      case 'HUMAN_REVIEW_REQUIRED':
        return <IconUser />;
      case 'HUMAN_APPROVED':
        return <IconCheckCircle />;
      case 'HUMAN_REJECTED':
        return <IconCloseCircle />;
      case 'TENANT_ISOLATION_VIOLATION':
        return <IconWarningCircle />;
      case 'SECRET_MASKING_APPLIED':
        return <IconShieldCheck />;
      case 'ANONYMOUS_EXECUTION_BLOCKED':
        return <IconWarningCircle />;
      default:
        return <IconClockCircle />;
    }
  };
  
  // Get color based on event type
  const getEventColor = (eventType) => {
    switch (eventType) {
      case 'EXECUTION_CREATED':
        return 'blue';
      case 'EXECUTION_STARTED':
        return 'green';
      case 'PROVIDER_SELECTED':
        return 'teal';
      case 'PROVIDER_FAILED':
        return 'red';
      case 'FALLBACK_USED':
        return 'orange';
      case 'EXECUTION_COMPLETED':
        return 'green';
      case 'EXECUTION_FAILED':
        return 'red';
      case 'HUMAN_REVIEW_REQUIRED':
        return 'purple';
      case 'HUMAN_APPROVED':
        return 'green';
      case 'HUMAN_REJECTED':
        return 'red';
      case 'TENANT_ISOLATION_VIOLATION':
        return 'red';
      case 'SECRET_MASKING_APPLIED':
        return 'gray';
      case 'ANONYMOUS_EXECUTION_BLOCKED':
        return 'orange';
      default:
        return 'gray';
    }
  };
  
  // Format timestamp for display
  const formatTimestamp = (timestamp) => {
    if (!timestamp) return '';
    const date = new Date(timestamp);
    return {
      date: date.toLocaleDateString(),
      time: date.toLocaleTimeString(),
      full: date.toLocaleString(),
    };
  };
  
  // Render event card content based on event type
  const renderEventContent = (event) => {
    const time = formatTimestamp(event.timestamp);
    
    return (
      <Card 
        size="small" 
        style={{ 
          marginBottom: '8px',
          borderLeft: `3px solid ${theme.colors.primary}`,
        }}
      >
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
          <Text strong>{event.event_type?.replace('_', ' ') || 'Event'}</Text>
          <Tag color={getEventColor(event.event_type)}>{time.time}</Tag>
        </div>
        
        <Descriptions column={1} size="small">
          {event.provider && (
            <Descriptions.Item label="Provider">{event.provider}</Descriptions.Item>
          )}
          {event.model && (
            <Descriptions.Item label="Model">{event.model}</Descriptions.Item>
          )}
          {event.actor && (
            <Descriptions.Item label="Actor">{event.actor}</Descriptions.Item>
          )}
          {event.details && Object.keys(event.details).length > 0 && (
            <Descriptions.Item label="Details">
              <pre style={{ 
                margin: 0, 
                whiteSpace: 'pre-wrap',
                backgroundColor: theme.colors.background,
                padding: '8px',
                borderRadius: '4px',
                fontSize: '12px',
              }}>
                {JSON.stringify(event.details, null, 2)}
              </pre>
            </Descriptions.Item>
          )}
        </Descriptions>
      </Card>
    );
  };
  
  return (
    <div className="audit-timeline">
      <div style={{ marginBottom: '16px' }}>
        <Text strong>Execution Timeline: </Text>
        <Text code>{executionId?.substring(0, 16)}</Text>
      </div>
      
      <Timeline direction="vertical" reverse={false}>
        {events && events.length > 0 ? (
          events.map((event, index) => (
            <Timeline.Item
              key={event.event_id || index}
              color={getEventColor(event.event_type)}
              dot={getEventIcon(event.event_type)}
            >
              {renderEventContent(event)}
            </Timeline.Item>
          ))
        ) : (
          <Timeline.Item>
            <Card size="small" style={{ opacity: 0.7 }}>
              <Text type="secondary">No timeline events available</Text>
            </Card>
          </Timeline.Item>
        )}
      </Timeline>
      
      {/* Draft Only Indicator */}
      <div style={{ 
        marginTop: '24px', 
        padding: '16px', 
        backgroundColor: theme.colors.warning + '20',
        border: `1px solid ${theme.colors.warning}`,
        borderRadius: '8px',
        textAlign: 'center',
      }}>
        <Text strong style={{ color: theme.colors.warning }}>
          DRAFT ONLY — AUDIT DATA FOR VISUALIZATION ONLY
        </Text>
      </div>
    </div>
  );
};

export default AuditTimeline;
