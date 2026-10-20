// Bid Win Prediction Engine
// Predicts bid success probability based on historical data and current project factors

import type { ProjectOutput } from '../../mock/bid-intelligence';

export interface WinPredictionResult {
  projectId: number;
  winRate: number;
  confidence: number;
  strengthFactors: string[];
  riskFactors: string[];
  improvementSuggestions: string[];
  aiGenerated: boolean;
  createdAt: string;
}

export interface PredictionFactors {
  project: ProjectOutput;
  historicalWinRate: number;
  competitorAnalysis: {
    priceAdvantage: number;
    technicalAdvantage: number;
    relationshipStrength: number;
    overallRisk: number;
  };
  customerFactors: {
    satisfactionScore: number;
    paymentHistory: string;
    procurementFrequency: number;
    pastRelationship: number;
  };
  strategyFactors: {
    priceStrategy: string;
    technicalSolutionQuality: number;
    serviceLevel: number;
    innovation: number;
  };
}

export class BidWinPredictionEngine {
  // Weight factors for the prediction model
  private static readonly WEIGHTS = {
    historicalWinRate: 0.25,
    competitiveAnalysis: 0.30,
    customerRelationship: 0.20,
    strategyStrength: 0.25
  };

  // Predict win rate based on input factors
  static predictWinRate(factors: PredictionFactors): WinPredictionResult {
    // Calculate component scores
    const historicalScore = factors.historicalWinRate;
    
    const competitiveScore = this.calculateCompetitiveScore(factors.competitorAnalysis);
    const customerScore = this.calculateCustomerScore(factors.customerFactors);
    const strategyScore = this.calculateStrategyScore(factors.strategyFactors);
    
    // Weighted average calculation
    const weightedWinRate = 
      historicalScore * this.WEIGHTS.historicalWinRate +
      competitiveScore * this.WEIGHTS.competitiveAnalysis +
      customerScore * this.WEIGHTS.customerRelationship +
      strategyScore * this.WEIGHTS.strategyStrength;
    
    // Calculate confidence (higher consistency = higher confidence)
    const consistency = this.calculateConsistency(
      historicalScore, 
      competitiveScore, 
      customerScore, 
      strategyScore
    );
    
    const confidence = Math.min(0.98, Math.max(0.5, consistency));
    
    // Generate factors contributing to win probability
    const strengthFactors = this.identifyStrengthFactors(factors, weightedWinRate);
    const riskFactors = this.identifyRiskFactors(factors, weightedWinRate);
    const improvementSuggestions = this.generateImprovementSuggestions(factors);
    
    return {
      projectId: factors.project.id,
      winRate: Math.round(weightedWinRate * 100) / 100,
      confidence: Math.round(confidence * 100) / 100,
      strengthFactors,
      riskFactors,
      improvementSuggestions,
      aiGenerated: true,
      createdAt: new Date().toISOString()
    };
  }

  // Calculate competitive score from competitor analysis
  private static calculateCompetitiveScore(competitor: PredictionFactors['competitorAnalysis']): number {
    // Higher competitor analysis values = lower competition = higher score
    const competitionLevel = 
      (1 - competitor.priceAdvantage / 100) * 0.4 +
      (1 - competitor.technicalAdvantage / 100) * 0.4 +
      (1 - competitor.relationshipStrength / 100) * 0.2;
    
    return Math.max(0, Math.min(1, 1 - competitionLevel));
  }

  // Calculate customer relationship score
  private static calculateCustomerScore(customer: PredictionFactors['customerFactors']): number {
    // Combine customer metrics into a score
    const paymentHistoryScore = customer.paymentHistory === 'on_time' ? 1 : 
                               customer.paymentHistory === 'delayed' ? 0.7 : 0.5;
    
    const score = 
      customer.pastRelationship / 100 * 0.5 +
      customer.satisfactionScore / 100 * 0.3 +
      paymentHistoryScore * 0.2;
    
    return Math.max(0, Math.min(1, score));
  }

  // Calculate strategy strength score
  private static calculateStrategyScore(strategy: PredictionFactors['strategyFactors']): number {
    const quality = strategy.technicalSolutionQuality / 100;
    const service = strategy.serviceLevel / 100;
    const innovation = strategy.innovation / 100;
    
    let priceAdjustment = 0;
    switch (strategy.priceStrategy) {
      case 'aggressive': priceAdjustment = 1; break;
      case 'premium': priceAdjustment = 0.7; break;
      case 'competitive': priceAdjustment = 0.9; break;
      default: priceAdjustment = 0.8;
    }
    
    const score = quality * 0.35 + service * 0.25 + innovation * 0.2 + priceAdjustment * 0.2;
    return Math.max(0, Math.min(1, score));
  }

  // Calculate consistency of the factors (higher = more consistent, higher confidence)
  private static calculateConsistency(...scores: number[]): number {
    // Standard deviation to measure consistency
    const mean = scores.reduce((a, b) => a + b, 0) / scores.length;
    const variance = scores.reduce((sum, score) => sum + Math.pow(score - mean, 2), 0) / scores.length;
    const stdDev = Math.sqrt(variance);
    
    // Convert variance to confidence (lower variance = higher confidence)
    // Variance 0 → confidence 0.9, variance 0.5 → confidence 0.5, variance 1 → confidence 0.2
    const confidence = Math.max(0.2, Math.min(0.98, 0.9 - stdDev * 0.7));
    
    return confidence;
  }

  // Identify specific strengths contributing to win probability
  private static identifyStrengthFactors(
    factors: PredictionFactors, 
    finalScore: number
  ): string[] {
    const strengths: string[] = [];
    
    if (factors.historicalWinRate > 0.7) {
      strengths.push(`历史中标率较高 (${Math.round(factors.historicalWinRate * 100)}%)`);
    }
    
    if (factors.strategyFactors.technicalSolutionQuality > 85) {
      strengths.push('技术方案质量优异');
    }
    
    if (factors.customerFactors.pastRelationship > 80) {
      strengths.push('客户关系基础良好');
    }
    
    if (factors.competitorAnalysis.priceAdvantage > 80) {
      strengths.push('具备价格竞争优势');
    }
    
    if (factors.strategyFactors.innovation > 75) {
      strengths.push('方案创新性领先');
    }
    
    return strengths.slice(0, 5);
  }

  // Identify risk factors that could lower win probability
  private static identifyRiskFactors(
    factors: PredictionFactors, 
    finalScore: number
  ): string[] {
    const risks: string[] = [];
    
    if (factors.competitorAnalysis.priceAdvantage < 50) {
      risks.push('价格竞争劣势明显');
    }
    
    if (factors.strategyFactors.serviceLevel < 60) {
      risks.push('服务水平需重点提升');
    }
    
    if (factors.customerFactors.pastRelationship < 50) {
      risks.push('客户关系有待加强');
    }
    
    if (factors.historicalWinRate < 0.4) {
      risks.push('历史中标率偏低');
    }
    
    if (factors.competitorAnalysis.technicalAdvantage < 60) {
      risks.push('技术竞争力不足');
    }
    
    return risks.slice(0, 5);
  }

  // Generate actionable improvement suggestions
  private static generateImprovementSuggestions(factors: PredictionFactors): string[] {
    const suggestions: string[] = [];
    
    if (factors.competitorAnalysis.priceAdvantage < 50) {
      suggestions.push('调研对手价格策略，优化报价结构提升竞争力');
    }
    
    if (factors.strategyFactors.technicalSolutionQuality < 70) {
      suggestions.push('强化技术方案设计，突出核心技术优势');
    }
    
    if (factors.customerFactors.pastRelationship < 60) {
      suggestions.push('加强客户沟通，深入了解真实需求痛点');
    }
    
    if (factors.strategyFactors.serviceLevel < 75) {
      suggestions.push('完善服务保障体系，增加本地化服务承诺');
    }
    
    if (factors.competitorAnalysis.overallRisk > 0.7) {
      suggestions.push('差异化竞争策略，聚焦对手弱点制定针对性方案');
    }
    
    return suggestions.slice(0, 5);
  }

  // Batch predict for multiple projects
  static batchPredict(projects: ProjectOutput[]): WinPredictionResult[] {
    return projects.map(project => {
      // Generate mock factors for batch prediction
      const mockFactors: PredictionFactors = {
        project,
        historicalWinRate: 0.3 + Math.random() * 0.5, // Random between 0.3-0.8
        competitorAnalysis: {
          priceAdvantage: 40 + Math.random() * 50,
          technicalAdvantage: 50 + Math.random() * 40,
          relationshipStrength: 30 + Math.random() * 60,
          overallRisk: Math.random()
        },
        customerFactors: {
          satisfactionScore: 60 + Math.random() * 35,
          paymentHistory: ['on_time', 'delayed', 'pending'][Math.floor(Math.random() * 3)] as any,
          procurementFrequency: Math.floor(Math.random() * 10) + 1,
          pastRelationship: Math.floor(Math.random() * 100)
        },
        strategyFactors: {
          priceStrategy: ['aggressive', 'premium', 'competitive'][Math.floor(Math.random() * 3)] as any,
          technicalSolutionQuality: 60 + Math.random() * 35,
          serviceLevel: 50 + Math.random() * 45,
          innovation: 40 + Math.random() * 55
        }
      };
      
      return this.predictWinRate(mockFactors);
    });
  }
}
