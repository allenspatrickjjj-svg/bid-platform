import React, { useState, useEffect } from 'react';
import { 
  Card, 
  Title, 
  Text, 
  Space, 
  Select, 
  DatePicker, 
  Button, 
  Table, 
  Tag,
  Row,
  Col,
  Spin,
  Alert,
  Typography,
} from '@arco-design/web-react';
import { 
  IconClockCircle, 
  IconFilter, 
  IconRefresh, 
  IconServer,
  IconUser,
  IconShieldCheck,
} from '@arco-design/web-react/icon';
import { useParams } from 'react-router-dom';
import { useTheme } from '../theme';
import { api } from '../api';
import AuditTimeline from '../components/AuditTimeline';
import ProviderStatusBadge from '../components/ProviderStatusBadge';

const { RangePicker } = DatePicker;
const { Paragraph } = Typography;

/**
 * AI Audit Timeline Page (Phase 5 Frontend)
 * 
 * Implements:
 * - Execution Timeline visualization
 * - Provider history tracking
 * - Fallback history
 * - Human approval audit trail
 * - Security events monitoring
 * 
 * Security Boundary:
 * - All data is tenant-isolated
 * - No sensitive data exposed
 * - Draft Only visualization (read-only)
 */
const AIAuditTimeline = () => {
  const theme = useTheme();
  const { executionId } = useParams();
  
  // State management
  const [loading, setLoading] = useState(false);
  const [timelineEvents, setTimelineEvents] = useState([]);
  const [providerHistory, setProviderHistory] = useState([]);
  const [fallbackHistory, setFallbackHistory] = useState([]);
  const [approvalHistory, setApprovalHistory] = useState([]);
  const [securityEvents, setSecurityEvents] = useState([]);
  const [activeTab, setActiveTab] = useState('timeline');
  const [timeRange, setTimeRange] = useState();
  
  // Load audit data based on active tab
  const loadAuditData = async () => {
    setLoading(true);
    try {
      switch (activeTab) {
        case 'timeline':
          if (executionId) {
            const result = await api.getExecutionTimeline(executionId);
            setTimelineEvents(result.events || []);
          }
          break;
        case 'providers':
          const providerResult = await api.getProviderHistory();
          setProviderHistory(providerResult.providers || []);
          break;
        case 'fallbacks':
          const fallbackResult = await api.getFallbackHistory();
          setFallbackHistory(fallbackResult.fallbacks || []);
          break;
        case 'approvals':
          const approvalResult = await api.getHumanApprovalHistory();
          setApprovalHistory(approvalResult.human_approvals || []);
          break;
        case 'security':
          const securityResult = await api.getSecurityEvents();
          setSecurityEvents(securityResult.security_events || []);
          break;
        default:
          break;
      }
    } catch (error) {
      console.error('Failed to load audit data:', error);
    } finally {
      setLoading(false);
    }
  };
  
  // Initial load when tab changes or executionId changes
  useEffect(() => {
    loadAuditData();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab, executionId]);
  
  // Tab configuration
  const tabs = [
    { key: 'timeline', title: 'Execution Timeline', icon: <IconClockCircle /> },
    { key: 'providers', title: 'Provider History', icon: <IconServer /> },
    { key: 'fallbacks', title: 'Fallback History', icon: <IconShieldCheck /> },
    { key: 'approvals', title: 'Human Approvals', icon: <IconUser /> },
    { key: 'security', title: 'Security Events', icon: <IconShieldCheck /> },
  ];
  
  // Table columns for different views
  const providerColumns = [
    { title: 'Provider', dataIndex: 'provider', key: 'provider', render: (val) => <ProviderStatusBadge provider={val} status="available" /> },
    { title: 'Event Type', dataIndex: 'event_type', key: 'event_type' },
    { title: 'Timestamp', dataIndex: 'timestamp', key: 'timestamp', render: (val) => new Date(val).toLocaleString() },
    { title: 'Status', dataIndex: 'status', key: 'status', render: (val) => <Tag color={val === 'failed' ? 'red' : 'green'}>{val}</Tag> },
  ];
  
  const fallbackColumns = [
    { title: 'From Provider', dataIndex: 'from_provider', key: 'from_provider' },
    { title: 'To Provider', dataIndex: 'to_provider', key: 'to_provider' },
    { title: 'Timestamp', dataIndex: 'timestamp', key: 'timestamp', render: (val) => new Date(val).toLocaleString() },
    { title: 'Reason', dataIndex: 'details', key: 'details', render: (val) => val?.error || '-' },
  ];
  
  const approvalColumns = [
    { title: 'Execution ID', dataIndex: 'execution_id', key: 'execution_id', render: (val) => val?.substring(0, 12) + '...' },
    { title: 'Action', dataIndex: 'action', key: 'action', render: (val) => <Tag color={val === 'approve' ? 'green' : 'red'}>{val?.toUpperCase()}</Tag> },
    { title: 'Reviewer', dataIndex: 'reviewer', key: 'reviewer' },
    { title: 'Timestamp', dataIndex: 'timestamp', key: 'timestamp', render: (val) => new Date(val).toLocaleString() },
    { title: 'Comments', dataIndex: 'comments', key: 'comments', ellipsis: true },
  ];
  
  const securityColumns = [
    { title: 'Event Type', dataIndex: 'event_type', key: 'event_type', render: (val) => <Tag color="orange">{val}</Tag> },
    { title: 'Timestamp', dataIndex: 'timestamp', key: 'timestamp', render: (val) => new Date(val).toLocaleString() },
    { title: 'Details', dataIndex: 'details', key: 'details', render: (val) => {
      if (typeof val === 'object') {
        return <span>{JSON.stringify(val).substring(0, 50)}...</span>;
      }
      return String(val || '-').substring(0, 50) + '...';
    }},
  ];
  
  // Render content based on active tab
  const renderTabContent = () => {
    if (loading) {
      return (
        <div style={{ textAlign: 'center', padding: '40px' }}>
          <Spin size="large" />
          <div style={{ marginTop: '16px' }}>Loading audit data...</div>
        </div>
      );
    }
    
    switch (activeTab) {
      case 'timeline':
        return <AuditTimeline events={timelineEvents} executionId={executionId} />;
      
      case 'providers':
        return (
          <Table 
            columns={providerColumns} 
            dataSource={providerHistory} 
            pagination={{ pageSize: 20 }}
            rowKey={(record) => record.event_id || Math.random()}
          />
        );
      
      case 'fallbacks':
        return (
          <Table 
            columns={fallbackColumns} 
            dataSource={fallbackHistory} 
            pagination={{ pageSize: 20 }}
            rowKey={(record) => record.event_id || Math.random()}
          />
        );
      
      case 'approvals':
        return (
          <Table 
            columns={approvalColumns} 
            dataSource={approvalHistory} 
            pagination={{ pageSize: 20 }}
            rowKey={(record) => record.event_id || Math.random()}
          />
        );
      
      case 'security':
        return (
          <Table 
            columns={securityColumns} 
            dataSource={securityEvents} 
            pagination={{ pageSize: 20 }}
            rowKey={(record) => record.event_id || Math.random()}
          />
        );
      
      default:
        return <Empty description="Select a tab to view audit data" />;
    }
  };
  
  return (
    <div className="ai-audit-timeline" style={{ padding: '24px' }}>
      <Title heading={2}>AI Audit Center</Title>
      
      {/* Security Boundary Warning */}
      <Alert
        type="warning"
        showIcon
        title="Draft Only - Audit Data Visualization"
        content="All audit data is for visualization only. No sensitive data is exposed, and all operations are read-only per security constraints."
        style={{ marginBottom: '24px' }}
      />
      
      {/* Execution ID display if present */}
      {executionId && (
        <Card size="small" style={{ marginBottom: '24px' }}>
          <Space>
            <Text strong>Execution ID:</Text>
            <Text code>{executionId}</Text>
          </Space>
        </Card>
      )}
      
      {/* Filter Bar */}
      <Card style={{ marginBottom: '24px' }}>
        <Row gutter={16} align="middle">
          <Col span={6}>
            <Text strong>Time Range:</Text>
          </Col>
          <Col span={12}>
            <RangePicker 
              onChange={(val) => setTimeRange(val)}
              style={{ width: '100%' }}
            />
          </Col>
          <Col span={6} style={{ textAlign: 'right' }}>
            <Button 
              icon={<IconRefresh />} 
              onClick={loadAuditData}
              loading={loading}
            >
              Refresh
            </Button>
          </Col>
        </Row>
      </Card>
      
      {/* Tabs */}
      <Card>
        <div style={{ marginBottom: '16px' }}>
          <Space size="large">
            {tabs.map((tab) => (
              <Button
                key={tab.key}
                type={activeTab === tab.key ? 'primary' : 'text'}
                icon={tab.icon}
                onClick={() => setActiveTab(tab.key)}
              >
                {tab.title}
              </Button>
            ))}
          </Space>
        </div>
        
        {/* Tab Content */}
        <div style={{ minHeight: '400px' }}>
          {renderTabContent()}
        </div>
      </Card>
    </div>
  );
};

export default AIAuditTimeline;
