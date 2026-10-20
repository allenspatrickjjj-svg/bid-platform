import React, { useState, useEffect } from 'react';
import { 
  Card, 
  Typography, 
  Space, 
  Button, 
  Input, 
  Tag, 
  Pagination, 
  Row, 
  Col,
  Empty,
  Spin,
  Alert,
  Modal,
} from '@arco-design/web-react';
import { 
  IconRefresh, 
  IconSearch, 
  IconFilter, 
  IconPlus,
  IconEye,
  IconCheck,
  IconClose,
} from '@arco-design/web-react/icon';
import { useTheme } from '../theme';
import { api } from '../api';
import AIReviewCard from '../components/AIReviewCard';
import AIOutputViewer from '../components/AIOutputViewer';
import ApprovalDialog from '../components/ApprovalDialog';
import RejectDialog from '../components/RejectDialog';

const { Title, Text, Paragraph } = Typography;
const { Search } = Input;

/**
 * AI Review Center Page (Phase 5 Frontend)
 * 
 * Implements:
 * - Pending Review List with pagination/filtering
 * - AI Output Preview with security warnings
 * - Human Actions (Approve with confirmation, Reject with reason)
 * - Draft Only security boundary enforced
 */
const AIReviewCenter = () => {
  const theme = useTheme();
  
  // State management
  const [loading, setLoading] = useState(false);
  const [reviews, setReviews] = useState([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  
  // Selection state for detail view and actions
  const [selectedReview, setSelectedReview] = useState(null);
  const [showDetail, setShowDetail] = useState(false);
  const [approveDialogVisible, setApproveDialogVisible] = useState(false);
  const [rejectDialogVisible, setRejectDialogVisible] = useState(false);
  const [actionLoading, setActionLoading] = useState(false);
  
  // Filters
  const [searchKeyword, setSearchKeyword] = useState('');
  const [statusFilter, setStatusFilter] = useState('pending');
  
  // Load reviews from API
  const loadReviews = async (pageNum = 1, size = pageSize) => {
    setLoading(true);
    try {
      const params = {
        skip: (pageNum - 1) * size,
        limit: size,
        status: statusFilter === 'all' ? undefined : statusFilter,
        search: searchKeyword,
      };
      
      const result = await api.listReviews(undefined, params);
      setReviews(result.reviews || []);
      setTotal(result.total || 0);
      setPage(pageNum);
    } catch (error) {
      console.error('Failed to load reviews:', error);
    } finally {
      setLoading(false);
    }
  };
  
  // Initial load and when filters change
  useEffect(() => {
    loadReviews(1);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [statusFilter, searchKeyword]);
  
  // Handle pagination
  const handlePageChange = (pageNum) => {
    setPage(pageNum);
    loadReviews(pageNum);
  };
  
  // Handle approve action
  const handleApprove = (review) => {
    setSelectedReview(review);
    setApproveDialogVisible(true);
  };
  
  // Confirm approve
  const confirmApprove = async (reviewId, data) => {
    setActionLoading(true);
    try {
      await api.approveReview(reviewId, data);
      setApproveDialogVisible(false);
      // Refresh list
      loadReviews(page);
      // Show success
      Modal.success({
        title: 'Review Approved',
        content: 'The AI output has been approved.',
      });
    } catch (error) {
      console.error('Approval failed:', error);
      Modal.error({
        title: 'Approval Failed',
        content: error.message || 'Failed to approve review',
      });
    } finally {
      setActionLoading(false);
    }
  };
  
  // Handle reject action
  const handleReject = (review) => {
    setSelectedReview(review);
    setRejectDialogVisible(true);
  };
  
  // Confirm reject
  const confirmReject = async (reviewId, data) => {
    setActionLoading(true);
    try {
      await api.rejectReview(reviewId, data);
      setRejectDialogVisible(false);
      // Refresh list
      loadReviews(page);
      // Show success
      Modal.success({
        title: 'Review Rejected',
        content: 'The AI output has been rejected.',
      });
    } catch (error) {
      console.error('Rejection failed:', error);
      Modal.error({
        title: 'Rejection Failed',
        content: error.message || 'Failed to reject review',
      });
    } finally {
      setActionLoading(false);
    }
  };
  
  // View detail of a review
  const handleViewDetail = (review) => {
    setSelectedReview(review);
    setShowDetail(true);
  };
  
  return (
    <div className="ai-review-center" style={{ padding: '24px' }}>
      <Title heading={2}>AI Review Center</Title>
      
      {/* Security Boundary Banner */}
      <Alert
        type="warning"
        showIcon
        title="Draft Only - Security Boundary Enforced"
        content="All AI outputs are for draft review only. No automatic business data application occurs. All approvals/rejections are logged for audit trail."
        style={{ marginBottom: '24px' }}
      />
      
      {/* Filter Bar */}
      <Card style={{ marginBottom: '24px' }}>
        <Row gutter={16} align="middle">
          <Col span={8}>
            <Search
              placeholder="Search reviews..."
              value={searchKeyword}
              onChange={setSearchKeyword}
              onSearch={() => loadReviews(1)}
              allowClear
            />
          </Col>
          <Col span={8}>
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              style={{ 
                width: '100%', 
                padding: '8px 12px',
                borderRadius: '4px',
                border: `1px solid ${theme.colors.border}`,
              }}
            >
              <option value="pending">Pending Review</option>
              <option value="WAITING_HUMAN">Waiting Human</option>
              <option value="all">All Status</option>
            </select>
          </Col>
          <Col span={8} style={{ textAlign: 'right' }}>
            <Button 
              icon={<IconRefresh />} 
              onClick={() => loadReviews(1)}
              loading={loading}
            >
              Refresh
            </Button>
          </Col>
        </Row>
      </Card>
      
      {/* Reviews List */}
      <div style={{ marginBottom: '16px' }}>
        <Space style={{ marginBottom: '8px' }}>
          <Text strong>Pending Reviews ({total})</Text>
        </Space>
        
        {loading ? (
          <div style={{ textAlign: 'center', padding: '40px' }}>
            <Spin size="large" />
            <div style={{ marginTop: '16px' }}>Loading reviews...</div>
          </div>
        ) : reviews.length > 0 ? (
          <>
            {reviews.map((review) => (
              <AIReviewCard
                key={review.execution_id}
                review={review}
                onView={() => handleViewDetail(review)}
                onApprove={() => handleApprove(review)}
                onReject={() => handleReject(review)}
                loading={actionLoading}
              />
            ))}
            
            {/* Pagination */}
            <div style={{ display: 'flex', justifyContent: 'center', marginTop: '24px' }}>
              <Pagination
                current={page}
                total={total}
                pageSize={pageSize}
                onChange={handlePageChange}
                showSizeChanger={false}
              />
            </div>
          </>
        ) : (
          <Empty
            description="No pending reviews found"
            style={{ padding: '40px' }}
          />
        )}
      </div>
      
      {/* Detail Drawer (when showDetail is true) */}
      {showDetail && selectedReview && (
        <div style={{ 
          position: 'fixed', 
          top: '10%', 
          right: '5%', 
          width: '50%', 
          height: '80%',
          backgroundColor: 'white',
          borderRadius: '8px',
          boxShadow: '0 4px 20px rgba(0,0,0,0.15)',
          padding: '24px',
          zIndex: 1000,
          overflow: 'auto',
        }}>
          <div style={{ 
            display: 'flex', 
            justifyContent: 'space-between', 
            alignItems: 'center',
            marginBottom: '16px',
          }}>
            <Title heading={3}>Review Detail</Title>
            <Button 
              type="text" 
              icon={<IconClose />}
              onClick={() => setShowDetail(false)}
            />
          </div>
          
          <AIOutputViewer
            review={selectedReview}
            content={selectedReview?.content || 'Content preview not available'}
            context={{
              project: selectedReview?.project,
              provider: selectedReview?.provider,
              model: selectedReview?.model,
              created: selectedReview?.created_at,
            }}
            securityWarnings={[
              {
                type: 'info',
                title: 'Draft Only',
                message: 'This output is draft-only and will not be applied automatically.'
              },
              {
                type: 'warning',
                title: 'Human Approval Required',
                message: 'All applications to business data require explicit human approval.'
              },
            ]}
            onApprove={() => {
              setShowDetail(false);
              handleApprove(selectedReview);
            }}
            onReject={() => {
              setShowDetail(false);
              handleReject(selectedReview);
            }}
          />
        </div>
      )}
      
      {/* Approval Dialog */}
      <ApprovalDialog
        visible={approveDialogVisible}
        onCancel={() => setApproveDialogVisible(false)}
        onOk={(reviewId, data) => confirmApprove(reviewId, data)}
        loading={actionLoading}
        reviewId={selectedReview?.execution_id}
        executionId={selectedReview?.execution_id}
      />
      
      {/* Reject Dialog */}
      <RejectDialog
        visible={rejectDialogVisible}
        onCancel={() => setRejectDialogVisible(false)}
        onOk={(reviewId, data) => confirmReject(reviewId, data)}
        loading={actionLoading}
        reviewId={selectedReview?.execution_id}
        executionId={selectedReview?.execution_id}
      />
    </div>
  );
};

export default AIReviewCenter;
