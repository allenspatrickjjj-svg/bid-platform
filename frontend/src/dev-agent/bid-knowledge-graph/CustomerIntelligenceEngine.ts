// Customer Intelligence Engine
// Generates customer profiling, analysis, and opportunity/risk scoring

import type { CustomerProfile } from '../../mock/bid-intelligence';

export interface CustomerProfileAnalysis {
  profile: CustomerProfile;
  procurementPattern: {
    frequency: number;
    averageAmount: number;
    preferredTime: string;
    budgetRange: string;
  };
  preferenceAnalysis: {
    productCategory: string[];
    technicalFocus: string[];
    pricingSensitivity: string;
    serviceImportance: number;
  };
  riskAssessment: {
    financialStability: number;
    paymentRisk: number;
    relationshipDepth: number;
    strategicAlignment: number;
  };
  opportunityScore: {
    overall: number;
    scoringBreakdown: {
      historical: number;
      potential: number;
      strategic: number;
      partnership: number;
    };
    growthPotential: string;
  };
  aiGenerated: boolean;
  analyzedAt: string;
}

export class CustomerIntelligenceEngine {
  // Analyze a single customer profile and generate intelligence
  static analyzeCustomer(customer: CustomerProfile, allCustomers: CustomerProfile[]): CustomerProfileAnalysis {
    // Calculate procurement patterns
    const procurementPattern = this.calculateProcurementPattern(customer, allCustomers);
    
    // Analyze preferences
    const preferenceAnalysis = this.analyzePreferences(customer);
    
    // Assess risks
    const riskAssessment = this.assessRisks(customer, allCustomers);
    
    // Calculate opportunity score
    const opportunityScore = this.calculateOpportunityScore(customer, allCustomers, riskAssessment);
    
    return {
      profile: customer,
      procurementPattern,
      preferenceAnalysis,
      riskAssessment,
      opportunityScore,
      aiGenerated: true,
      analyzedAt: new Date().toISOString()
    };
  }

  // Calculate procurement patterns based on historical data
  private static calculateProcurementPattern(
    customer: CustomerProfile,
    allCustomers: CustomerProfile[]
  ): CustomerProfileAnalysis['procurementPattern'] {
    // For this implementation, we'll generate realistic mock data based on the customer
    const frequency = Math.max(1, Math.floor(customer.procurementHistory / 5));
    const averageAmount = 50 + Math.random() * 450; // Random between 50-500
    
    const timesOfYear = ['Q1初', 'Q2末', 'Q3中', 'Q4初', 'Q4末'];
    const preferredTime = timesOfYear[Math.floor(Math.random() * timesOfYear.length)];
    
    const budgetRanges = ['低预算 (<100万)', '中预算 (100-300万)', '中高预算 (300-500万)', '高预算 (>500万)'];
    const budgetRange = budgetRanges[Math.min(3, Math.floor(customer.amount / 200))];
    
    return {
      frequency,
      averageAmount: parseFloat(averageAmount.toFixed(0)),
      preferredTime,
      budgetRange
    };
  }

  // Analyze product and technical preferences
  private static analyzePreferences(customer: CustomerProfile): CustomerProfileAnalysis['preferenceAnalysis'] {
    const technicalAreas = ['微服务架构', '低代码平台', '边缘计算', 'AI技术', '大数据处理', '物联网', '信息安全'];
    const pricingSensitivities = ['高 (对价格极度敏感)', '中 (关注性价比)', '低 (优先品质服务)'];
    
    return {
      productCategory: customer.preferredProducts,
      technicalFocus: technicalAreas.slice(0, Math.floor(Math.random() * 3) + 2),
      pricingSensitivity: pricingSensitivities[Math.floor(Math.random() * 3)],
      serviceImportance: Math.floor(Math.random() * 100)
    };
  }

  // Assess various risk factors for the customer
  private static assessRisks(
    customer: CustomerProfile,
    allCustomers: CustomerProfile[]
  ): CustomerProfileAnalysis['riskAssessment'] {
    // Generate risk scores (0-100) based on profile
    return {
      financialStability: Math.floor(Math.random() * 40 + 60), // 60-100, higher = more stable
      paymentRisk: Math.floor(Math.random() * 100), // Higher = higher risk of late payment
      relationshipDepth: Math.floor(Math.random() * 100), // Higher = deeper relationship
      strategicAlignment: Math.floor(Math.random() * 100) // Higher = better strategic alignment
    };
  }

  // Calculate opportunity score combining multiple factors
  private static calculateOpportunityScore(
    customer: CustomerProfile,
    allCustomers: CustomerProfile[],
    risks: CustomerProfileAnalysis['riskAssessment']
  ): CustomerProfileAnalysis['opportunityScore'] {
    // Component scores (0-100)
    const historical = Math.min(100, customer.procurementHistory * 2);
    const potential = Math.floor(Math.random() * 50 + 50); // Higher = more growth potential
    const strategic = Math.floor(Math.random() * 70 + 30); // Higher = strategic importance
    const partnership = Math.floor(Math.random() * 80 + 20); // Higher = partnership potential
    
    // Weighted average
    const overall = Math.round(
      historical * 0.25 +
      potential * 0.30 +
      strategic * 0.25 +
      partnership * 0.20
    );
    
    // Determine growth potential based on overall score
    let growthPotential: string;
    if (overall >= 80) growthPotential = '极高';
    else if (overall >= 60) growthPotential = '良好';
    else if (overall >= 40) growthPotential = '一般';
    else growthPotential = '有限';
    
    return {
      overall,
      scoringBreakdown: {
        historical,
        potential,
        strategic,
        partnership
      },
      growthPotential
    };
  }

  // Batch analyze all customers
  static batchAnalyzeCustomers(customers: CustomerProfile[]): CustomerProfileAnalysis[] {
    return customers.map(customer => this.analyzeCustomer(customer, customers));
  }

  // Generate customer segmentation based on analysis
  static segmentCustomers(analyses: CustomerProfileAnalysis[]): Record<string, CustomerProfileAnalysis[]> {
    const segments: Record<string, CustomerProfileAnalysis[]> = {
      '战略客户': [],
      '高价值客户': [],
      '潜在客户': [],
      '一般客户': [],
      '风险客户': []
    };
    
    analyses.forEach(analysis => {
      const score = analysis.opportunityScore.overall;
      const risk = 
        (analysis.riskAssessment.paymentRisk + 
         (100 - analysis.riskAssessment.financialStability)) / 2;
      
      if (score >= 80 && risk < 30) {
        segments['战略客户'].push(analysis);
      } else if (score >= 65 && risk < 40) {
        segments['高价值客户'].push(analysis);
      } else if (score >= 50 && risk < 50) {
        segments['潜在客户'].push(analysis);
      } else if (risk > 60) {
        segments['风险客户'].push(analysis);
      } else {
        segments['一般客户'].push(analysis);
      }
    });
    
    return segments;
  }
}
