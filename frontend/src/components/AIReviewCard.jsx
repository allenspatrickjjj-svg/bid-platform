import React from 'react';
import { Card, Tag, Button, Space, Typography, Progress } from '@arco-design/web-react';
import { IconAlertCircle, IconClock, IconCalendar, IconEye } from '@arco-design/web-react/icon';
import { useTheme } from '../theme';

const { Text, Title } = Typography;

/**
 * AI Review Card Component
 * Displays a pending AI review with key details
 * Used in AI Review Center pending list
 */
const AIReviewCard = ({
  review,
  onView,
  onApprove,
  onReject,
  loading = false,
}) => {
  const theme = useTheme();
  
  // Get risk level color
  const getRiskColor = (riskLevel) => {
    switch (riskLevel?.toLowerCase()) {
      case 'high':
        return 'red';
      case 'medium':
        return 'orange';
      case 'low':
        return 'green';
      case 'info':
        return 'blue';
      default:
        return 'gray';
    }
  };
  
  // Format timestamp
  const formatTime = (timestamp) => {
    if (!timestamp) return '';
    const date = new Date(timestamp);
    return date.toLocaleString();
  };
  
  // Get status tag color
  const getStatusColor = (status) => {
    switch (status?.toLowerCase()) {
      case 'waiting_human':
        return 'orange';
      case 'approved':
        return 'green';
      case 'rejected':
        return 'red';
      case 'applied':
        return 'blue';
      default:
        return 'gray';
    }
  };
  
  return (
    <Card 
      className="ai-review-card"
      style={{ 
        marginBottom: '16px',
        borderLeft: `4px solid ${theme.colors.primary}`,
      }}
      hoverable
    >
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
        <div style={{ flex: 1 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '8px' }}>
            <Title heading={6} style={{ margin: 0 }}>
              Execution: {review.execution_id?.substring(0, 12)}...
            </Title>
            <Tag color={getStatusColor(review.status)}>{review.status}</Tag>
            {review.risk_level && (
              <Tag color={getRiskColor(review.risk_level)}>
                <IconAlertCircle /> {review.risk_level.toUpperCase()} RISK
              </Tag>
            )}
          </div>
          
          <div style={{ display: 'flex', gap: '16px', marginBottom: '12px', flexWrap: 'wrap' }}>
            <Text type="secondary">
              <IconClock style={{ marginRight: '4px' }} />
              Provider: {review.provider || 'Unknown'}
            </Text>
            <Text type="secondary">
              Model: {review.model || 'Unknown'}
            </Text>
            <Text type="secondary">
              <IconCalendar style={{ marginRight: '4px' }} />
              {formatTime(review.created_at)}
            </Text>
          </div>
          
          {review.project && (
            <div style={{ marginBottom: '8px' }}>
              <Text strong>Project: </Text>
              <Text>{review.project}</Text>
            </div>
          )}
          
          <div style={{ display: 'flex', gap: '8px', marginTop: '12px' }}>
            <Button 
              type="primary" 
              size="small"
              icon={<IconEye />}
              onClick={() => onView?.(review)}
              disabled={loading}
            >
              View Details
            </Button>
          </div>
        </div>
      </div>
      
      {/* Draft Only indicator as per security boundary */}
      <div style={{ 
        position: 'absolute', 
        top: '8px', 
        right: '8px',
        backgroundColor: theme.colors.warning,
        color: 'white',
        padding: '2px 8px',
        borderRadius: '4px',
        fontSize: '12px',
        fontWeight: 'bold',
      }}>
        DRAFT ONLY - HUMAN REVIEW REQUIRED
      </div>
    </Card>
  );
};

export default AIReviewCard;
