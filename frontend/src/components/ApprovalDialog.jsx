import React, { useState } from 'react';
import { Modal, Input, Form, Typography } from '@arco-design/web-react';

const { TextArea } = Input;
const { Title, Paragraph, Text } = Typography;

/**
 * Approval Dialog Component
 * Modal for confirming AI output approval with optional comments
 * Enforces confirmation flow per security requirements
 */
const ApprovalDialog = ({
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
      console.error('Approval validation failed:', error);
    }
  };
  
  return (
    <Modal
      title="Confirm AI Output Approval"
      visible={visible}
      onOk={handleOk}
      onCancel={onCancel}
      confirmLoading={loading}
      okText="Confirm Approval"
      cancelText="Cancel"
      autoFocus={false}
      width={600}
    >
      <div style={{ marginBottom: '16px' }}>
        <Paragraph>
          You are about to <Text strong>APPROVE</Text> the AI output for execution <Text code>{executionId}</Text>.
        </Paragraph>
        <Paragraph type="secondary">
          <Text italic>Important: Approved outputs will require explicit human action to apply to business data.
          They will NOT be automatically applied per security boundary requirements.</Text>
        </Paragraph>
      </div>
      
      <Form
        form={form}
        layout="vertical"
        initialValues={{
          comments: '',
          confirmed: false,
        }}
      >
        <Form.Item
          label="Confirmation"
          field="confirmed"
          rules={[
            { required: true, type: 'boolean', true: true, message: 'You must confirm approval' },
          ]}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <input type="checkbox" id="confirm-approval" />
            <label htmlFor="confirm-approval">
              I confirm that I have reviewed this AI output and approve it for human application.
            </label>
          </div>
        </Form.Item>
        
        <Form.Item
          label="Review Comments (Optional)"
          field="comments"
        >
          <TextArea
            placeholder="Add any comments about this approval (optional, for audit trail)"
            rows={4}
            maxLength={1000}
            showWordLimit
          />
        </Form.Item>
      </Form>
    </Modal>
  );
};

export default ApprovalDialog;
