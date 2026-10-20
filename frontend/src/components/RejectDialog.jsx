import React, { useState } from 'react';
import { Modal, Input, Form, Typography } from '@arco-design/web-react';

const { TextArea } = Input;
const { Title, Paragraph, Text } = Typography;

/**
 * Reject Dialog Component
 * Modal for rejecting AI output with mandatory reason collection
 * Enforces reason requirement per security requirements
 */
const RejectDialog = ({
  visible,
  onOk,
  onCancel,
  loading = false,
  reviewId,
  executionId,
}) => {
  const [form] = Form.useForm();
  
  const handleOk = async () => {
    try {
      const values = await form.validate();
      await onOk?.(reviewId, values);
      form.resetFields();
    } catch (error) {
      console.error('Rejection validation failed:', error);
    }
  };
  
  return (
    <Modal
      title="Reject AI Output"
      visible={visible}
      onOk={handleOk}
      onCancel={onCancel}
      confirmLoading={loading}
      okText="Confirm Rejection"
      cancelText="Cancel"
      status="danger"
      width={600}
    >
      <div style={{ marginBottom: '16px' }}>
        <Paragraph type="error">
          You are about to <Text strong>REJECT</Text> the AI output for execution <Text code>{executionId}</Text>.
        </Paragraph>
        <Paragraph type="secondary">
          All rejections are logged for audit trail per security requirements.
        </Paragraph>
      </div>
      
      <Form
        form={form}
        layout="vertical"
        initialValues={{
          reason: '',
        }}
      >
        <Form.Item
          label="Rejection Reason (Required)"
          field="reason"
          rules={[
            { required: true, message: 'Please provide a reason for rejection' },
            { minLength: 10, message: 'Reason must be at least 10 characters' },
            { maxLength: 1000, message: 'Reason cannot exceed 1000 characters' },
          ]}
        >
          <TextArea
            placeholder="Enter detailed reason for rejecting this AI output (required)"
            rows={6}
            maxLength={1000}
            showWordLimit
          />
        </Form.Item>
        
        <Form.Item
          label="Additional Notes (Optional)"
          field="comments"
        >
          <TextArea
            placeholder="Any additional comments or context (optional)"
            rows={3}
            maxLength={500}
            showWordLimit
          />
        </Form.Item>
      </Form>
    </Modal>
  );
};

export default RejectDialog;
