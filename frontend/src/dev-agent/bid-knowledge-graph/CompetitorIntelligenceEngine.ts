// Competitor Intelligence Engine
// Generates competitive analysis insights, price comparisons, and competitive positioning

import type { CompetitorInsight } from '../../mock/bid-intelligence';

export interface CompetitiveAnalysisResult {
  projectName: string;
  industry: string;
  region: string;
  selfAssessment: {
    priceAdvantage: number;
    technicalAdvantage: number;
    relationshipStrength: number;
    overall: number;
  };
  competitorInsights: CompetitorInsight[];
  positioning: {
    pricePosition: '高端定位' | '市场平均' | '价格竞争' | '低价策略';
    technologyPosition: '技术领先' | '同等水平' | '技术差距' | '明显落后';
    marketPosition: '市场领导者' | '主要参与者' | '新兴竞争者' | '小众厂商';
    overallPosition: '领先' | '优势' | '持平' | '劣势' | '落后';
  };
  insights: {
    opportunities: string[];
    threats: string[];
    recommendedActions: string[];
  };
  aiGenerated: boolean;
  analyzedAt: string;
}

export class CompetitorIntelligenceEngine {
  // Analyze a specific project's competitive landscape
  static analyzeProjectCompetition(
    projectName: string,
    industry: string,
    region: string,
    selfScore: { priceAdvantage: number; technicalAdvantage: number; relationshipStrength: number },
    competitorInsights: CompetitorInsight[]
  ): CompetitiveAnalysisResult {
    // Filter competitors relevant to this project industry and region
    const relevantCompetitors = this.filterRelevantCompetitors(competitorInsights, industry, region);
    
    // Calculate overall self assessment
    const overall = Math.round(
      (selfScore.priceAdvantage + selfScore.technicalAdvantage + selfScore.relationshipStrength) / 3
    );
    
    // Determine positioning
    const position = this.determinePositioning(selfScore, relevantCompetitors);
    
    // Generate insights
    const insights = this.generateInsights(selfScore, relevantCompetitors, position);
    
    return {
      projectName,
      industry,
      region,
      selfAssessment: {
        ...selfScore,
        overall
      },
      competitorInsights: relevantCompetitors,
      positioning: position,
      insights,
      aiGenerated: true,
      analyzedAt: new Date().toISOString()
    };
  }

  // Filter competitors relevant to the project's industry and region
  private static filterRelevantCompetitors(
    competitors: CompetitorInsight[],
    industry: string,
    region: string
  ): CompetitorInsight[] {
    // Simple mock filtering - in real implementation would use industry and region matching
    return competitors
      .filter(() => Math.random() > 0.3) // Randomly filter ~70% as relevant for this project
      .slice(0, 5); // Limit to top 5 most relevant competitors
  }

  // Determine company's competitive positioning based on scores and competitor data
  private static determinePositioning(
    selfScore: { priceAdvantage: number; technicalAdvantage: number; relationshipStrength: number },
    competitors: CompetitorInsight[]
  ): CompetitiveAnalysisResult['positioning'] {
    // Calculate average competitor strengths for comparison
    const avgPrice = competitors.reduce((sum, c) => sum + (100 - c.marketShare), 0) / Math.max(1, competitors.length);
    const avgTech = competitors.reduce((sum, c) => sum + (c.winRate / 1.5), 0) / Math.max(1, competitors.length);
    
    // Determine price positioning
    let pricePosition: CompetitiveAnalysisResult['positioning']['pricePosition'];
    if (selfScore.priceAdvantage > avgPrice + 15) pricePosition = '低价策略';
    else if (selfScore.priceAdvantage > avgPrice + 5) pricePosition = '价格竞争';
    else if (selfScore.priceAdvantage < avgPrice - 10) pricePosition = '高端定位';
    else pricePosition = '市场平均';
    
    // Determine technology positioning
    let technologyPosition: CompetitiveAnalysisResult['positioning']['technologyPosition'];
    if (selfScore.technicalAdvantage > avgTech + 15) technologyPosition = '技术领先';
    else if (Math.abs(selfScore.technicalAdvantage - avgTech) <= 10) technologyPosition = '同等水平';
    else if (selfScore.technicalAdvantage < avgTech - 15) technologyPosition = '明显落后';
    else technologyPosition = '技术差距';
    
    // Determine market position
    let marketPosition: CompetitiveAnalysisResult['positioning']['marketPosition'];
    const topMarketShare = Math.max(...competitors.map(c => c.marketShare), 0);
    const ownMarketShare = 50; // Mock - in real implementation would be actual
    
    if (ownMarketShare > topMarketShare * 0.8) marketPosition = '市场领导者';
    else if (ownMarketShare > topMarketShare * 0.4) marketPosition = '主要参与者';
    else if (ownMarketShare > topMarketShare * 0.1) marketPosition = '新兴竞争者';
    else marketPosition = '小众厂商';
    
    // Determine overall position
    const overallScore = (selfScore.priceAdvantage + selfScore.technicalAdvantage + selfScore.relationshipStrength) / 3;
    let overallPosition: CompetitiveAnalysisResult['positioning']['overallPosition'];
    
    if (overallScore >= 80) overallPosition = '领先';
    else if (overallScore >= 65) overallPosition = '优势';
    else if (overallScore >= 50) overallPosition = '持平';
    else if (overallScore >= 35) overallPosition = '劣势';
    else overallPosition = '落后';
    
    return {
      pricePosition,
      technologyPosition,
      marketPosition,
      overallPosition
    };
  }

  // Generate competitive insights (opportunities, threats, recommendations)
  private static generateInsights(
    selfScore: { priceAdvantage: number; technicalAdvantage: number; relationshipStrength: number },
    competitors: CompetitorInsight[],
    position: CompetitiveAnalysisResult['positioning']
  ): CompetitiveAnalysisResult['insights'] {
    const opportunities: string[] = [];
    const threats: string[] = [];
    const recommendedActions: string[] = [];
    
    // Generate opportunity insights
    if (selfScore.priceAdvantage > 70) {
      opportunities.push('价格竞争力显著，可强化低价策略或促销活动');
    }
    if (selfScore.technicalAdvantage > 80) {
      opportunities.push('技术优势明显，可在方案中突出核心技术亮点');
    }
    if (selfScore.relationshipStrength > 75) {
      opportunities.push('客户关系基础良好，可充分发挥现有合作优势');
    }
    
    // Generate threat insights
    competitors.forEach(comp => {
      if (comp.priceAdvantage < 40 && comp.marketShare > 15) {
        threats.push(`${comp.name}价格策略可能对中低端市场形成冲击`);
      }
      if (comp.technicalAdvantage > 90 && comp.winRate > 70) {
        threats.push(`${comp.name}技术领先优势明显，需重点关注其方案亮点`);
      }
    });
    
    // Generate recommended actions based on positioning
    if (position.pricePosition === '价格竞争' && position.overallPosition === '劣势') {
      recommendedActions.push('优化成本结构，提供更具竞争力的价格方案');
    }
    if (position.technologyPosition === '技术差距' && position.overallPosition !== '领先') {
      recommendedActions.push('提升技术方案设计，加强创新能力展示');
    }
    if (position.overallPosition === '领先') {
      recommendedActions.push('发挥综合优势，巩固市场地位，扩展服务边界');
    }
    
    return {
      opportunities: opportunities.slice(0, 3),
      threats: threats.slice(0, 3),
      recommendedActions: recommendedActions.slice(0, 3)
    };
  }

  // Batch analyze project competitions
  static batchAnalyzeProjects(
    projects: Array<{ name: string; industry: string; region: string }>,
    competitorInsights: CompetitorInsight[]
  ): CompetitiveAnalysisResult[] {
    return projects.map(project => {
      // Generate realistic self scores for each project
      const selfScore = {
        priceAdvantage: 40 + Math.random() * 50,
        technicalAdvantage: 50 + Math.random() * 45,
        relationshipStrength: 30 + Math.random() * 60
      };
      
      return this.analyzeProjectCompetition(
        project.name,
        project.industry,
        project.region,
        selfScore,
        competitorInsights
      );
    });
  }
}
