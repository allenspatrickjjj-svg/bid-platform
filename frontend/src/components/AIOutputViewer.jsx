import React, { useState } from 'react';
import { Card, Typography, Descriptions, Tag, Space, Alert, Button, Drawer } from '@arco-design/web-react';
import { IconEye, IconInfoCircle, IconAlertTriangle } from '@arco-design/web-react/icon';
import { useTheme } from '../theme';

const { Title, Text, Paragraph } = Typography;

/**
 * AI Output Viewer Component
 * Displays generated AI content with security indicators
 * Shows content preview, context summary, and security warnings
 */
const AIOutputViewer = ({
  review,
  content,
  context,
  securityWarnings = [],
  onApprove,
  onReject,
  loading = false,
  showSecurity = true,
}) => {
  const theme = useTheme();
  const [showFullContent, setShowFullContent] = useState(false);
  
  // Determine if content is being shown (Draft Only)
  const canApply = review?.action === 'APPROVED' && review?.applied !== true;
  
  return (
    <div className="ai-output-viewer">
      {/* Security Boundary Warning */}
      <Alert
        type="warning"
        showIcon
        icon={<IconAlertTriangle />}
        title="Draft Only - Security Boundary Enforced"
        content="This AI output is for review only and WILL NOT be automatically applied to business data. All applications require explicit human approval and audit logging."
        style={{ marginBottom: '16px' }}
      />
      
      {/* AI Generated Indicator */}
      <div style={{ 
        marginBottom: '16px', 
        display: 'flex', 
        alignItems: 'center', 
        gap: '8px' 
      }}>
        <Tag color="orange" size="large">
          <IconInfoCircle /> AI_GENERATED
        </Tag>
        {review?.status === 'WAITING_HUMAN' && (
          <Tag color="blue" size="large">WAITING_HUMAN</Tag>
        )}
      </div>
      
      {/* Content Preview */}
      <Card title="AI Output Preview" style={{ marginBottom: '16px' }}>
        <div style={{ 
          padding: '16px', 
          backgroundColor: theme.colors.background,
          borderRadius: '8px',
          border: `1px solid ${theme.colors.border}`,
        }}>
          <Paragraph ellipsis={{ rows: 10, expandable: true }}>
            {content || 'No content available or content masked for security'}
          </Paragraph>
          
          {content?.length > 500 && (
            <Button 
              type="text" 
              onClick={() => setShowFullContent(true)}
              icon={<IconEye />}
            >
              View Full Content
            </Button>
          )}
        </div>
      </Card>
      
      {/* Context Summary */}
      {context && (
        <Card title="Context Summary" style={{ marginBottom: '16px' }}>
          <Descriptions column={1} size="small">
            <Descriptions.Item label="Execution ID">{review?.execution_id}</Descriptions.Item>
            <Descriptions.Item label="Provider">{review?.provider || content?.provider}</Descriptions.Item>
            <Descriptions.Item label="Model">{review?.model || content?.model}</Descriptions.Item>
            <Descriptions.Item label="Created Time">
              {new Date(review?.ai_generated_at).toLocaleString()}
            </Descriptions.Item>
          </Descriptions>
        </Card>
      )}
      
      {/* Security Warnings */}
      {showSecurity && securityWarnings && securityWarnings.length > 0 && (
        <Card title="Security Warnings" style={{ marginBottom: '16px' }}>
          <Space direction="vertical" style={{ width: '100%' }}>
            {securityWarnings.map((warning, index) => (
              <Alert 
                key={index}
                type={warning.type === 'high' ? 'error' : warning.type === 'medium' ? 'warning' : 'info'}
                showIcon
                title={warning.title}
                content={warning.message}
              />
            ))}
          </Space>
        </Card>
      )}
      
      {/* Human Actions */}
      {review?.status === 'WAITING_HUMAN' && (
        <div style={{ 
          display: 'flex', 
          gap: '16px', 
          justifyContent: 'flex-end',
          marginTop: '24px' 
        }}>
          <Button 
            type="secondary" 
            status="danger"
            onClick={onReject}
            loading={loading}
          >
            Reject
          </Button>
          <Button 
            type="primary"
            onClick={onApprove}
            loading={loading}
          >
            Approve
          </Button>
        </div>
      )}
      
      {/* Full Content Drawer */}
      <Drawer
        title="Full AI Output Content"
        visible={showFullContent}
        onOk={() => setShowFullContent(false)}
        onCancel={() => setShowFullContent(false)}
        width={800}
      >
        <div style={{ 
          whiteSpace: 'pre-wrap', 
          padding: '16px',
          backgroundColor: theme.colors.background,
          border: `1px solid ${theme.colors.border}`,
          borderRadius: '8px',
          minHeight: '400px',
        }}>
          {content || 'Content not available'}
        </div>
      </Drawer>
    </div>
  );
};

export default AIOutputViewer;
