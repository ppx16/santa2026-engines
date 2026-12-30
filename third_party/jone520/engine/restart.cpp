// Independent population controller over fleongg V2 (Apache 2.0).
#include "body.h"
#include "cross.h"
struct Archive {
    vector<Graph> a;
    const int cap;
    Archive(int cap):cap(cap){}
    int distance(const Graph&g,int skip=-1) const{
        int d=g.n;
        for(int i=0;i<(int)a.size();i++)if(i!=skip)d=min(d,g.dist(a[i]));
        return d;
    }
    bool store(const Graph&g,Rng&rng){
        int d=INT_MAX,b=-1;
        for(int i=0;i<(int)a.size();++i){
            int v=g.dist(a[i]);if(v<d){b=i;d=v;}
        }
        if(b>=0&&d<max(3,g.n/32)){
            if(g.n>a[b].n||(g.n==a[b].n&&(d==0||rng(3))))return false;
            a[b]=g;return true;
        }
        if((int)a.size()<cap){a.push_back(g);return true;}
        // Evict a close duplicate before evicting one of the remote basins.
        double worst=-1e9;
        for(int i=0;i<cap;i++){
            double score=a[i].n-.035*min(distance(a[i],i),75)+.07*min(a[i].episodes,8)-a[i].reward;
            if(score>worst){worst=score;b=i;}
        }
        if(g.n-.035*min(d,75)>worst+.2)return false;
        a[b]=g;return true;
    }
};
struct Population:GC {
    Archive bank{48},frontier{24},remote{14};
    unique_ptr<GC> temp;
    int baseLen,limit,goal,origin=0,gen=0,mode=1;
    ll snapshot=0,planned=0,raw=0,splices=0,valid=0,locked=0;
    int bestRaw=INT_MAX;
    double start=0,end=0;
    Graph root;
    set<vector<u64>> seen;
    Population(const Puzzle&p,u64 seed):GC(p,seed*7919+13),temp(new GC(p,seed*997-1)){
        jobSeed=seed;rbShare=.49;oDeep=1;oH=1;oM=196;oRmCap=9;reuseRm=false;shrShare=0;
        schP=.9;detAdds=0;
    }
    double when() const{return clk()-start;}
    void emit(const char*label,const Graph&g){
        printf("%s %d %.5f %d %d",label,gen,when(),root.n?g.dist(root):0,g.n);
        for(u64 x:g.seq)printf(" %llu",x);
        printf("\n");fflush(stdout);
    }
    void evaluate(const Graph&g,bool strong=false){
        bestRaw=min(bestRaw,g.n);
        if(g.n>=limit)return;
        if(!strong&&!seen.insert(g.ord).second)return;
        ++raw;emit("RAW",g);
        if(!temp->loadSet(g.seq))abort();
        vector<Ins> prog;
        ++planned;
        if(!temp->place(prog,strong?1.2:.08,strong?120:5))return;
        int n=validateProg(P,prog);
        if(n<0||(int)prog.size()!=n)abort();
        if(n>=limit)return;
        limit=n;printf("PLAN %d %.4f %d",gen,when(),n);
        for(auto i:prog)printf(" %c %d %d %d",i.op,i.a,i.b,i.d);
        printf("\n");fflush(stdout);
    }
    int choose(vector<Graph>&v,bool far=false){
        int b=-1;double z=1e9;
        for(int i=0;i<(int)v.size();i++){
            auto&g=v[i];double x=(g.n-baseLen)*(far?.18:1.)+.32*g.episodes-g.reward;
            if(far)x-=.027*g.dist(root);
            x+=.89*log(max(1e-8,-log(max(1e-8,rng.u()))));
            if(x<z){z=x;b=i;}
        }
        return b;
    }
    // A disconnected cycle among shared vertices can break a cut. Reject it
    // unless a parent can repair all missing shared inputs at small actual cost.
    bool repair(Child&c,const Graph&a,const Graph&b,int allowance){
        if(temp->loadSet(c.values))return true;
        vector<u64> holes;
        for(int i=0;i<temp->nal;i++){
            int s=temp->al[i];u64 x=temp->val[s];
            if(!temp->vis[s]&&a.has(x)&&b.has(x))holes.push_back(x);
        }
        if(holes.empty())return false;
        vector<u64> extra;
        for(const Graph*g:{&a,&b}){
            unordered_set<u64> need(holes.begin(),holes.end());
            vector<u64> add;
            for(auto it=g->proof.rbegin();it!=g->proof.rend();++it){
                if(!need.count(it->v))continue;
                int s=temp->look(it->v);
                if(s>=0&&temp->vis[s])continue;
                if(s<0)add.push_back(it->v);
                need.insert(it->a);need.insert(it->b);
            }
            if(!add.empty()&&(extra.empty()||add.size()<extra.size()))extra=add;
        }
        if(extra.empty()||c.values.size()+extra.size()>(size_t)allowance)return false;
        c.values.insert(c.values.end(),extra.begin(),extra.end());
        return temp->loadSet(c.values);
    }
    Child make(const Graph&parent,int level){
        Child win;double bestScore=1e12;
        bool force=level&&mode>=4;
        int offset=2+int(rng(5)),trials=level?18:10;
        for(int b=0;b<trials;b++){
            const auto&donors=(force&&remote.a.size()>1&&rng(2))?remote.a:((rng(2)||frontier.a.size()<3)?bank.a:frontier.a);
            int j=rng(donors.size());
            if(level&&rng(3))for(int k=0;k<3;k++){
                int q=rng(donors.size());
                if(donors[q].dist(parent)>donors[j].dist(parent))j=q;
            }
            const Graph&donor=donors[j];if(donor.dist(parent)<4)continue;
            Splice splice(parent,donor);
            for(int k=0;k<7;k++){
                ++splices;
                Child c=splice.one(rng,8+rng(72),1+rng(level?5:3));
                int jump=min(c.fromA,c.fromB);
                int maxCost=max(parent.n,baseLen)+(level?14:7);
                if(jump<2||c.values.size()>(size_t)maxCost)continue;
                double score=int(c.values.size())-(level?.23:.09)*min(jump,level?65:30)+rng.u()*1.2;
                if(force){
                    int delta=int(c.values.size())-baseLen;
                    int transplanted=min(c.fromB,70);
                    score=max(0,delta-offset)*.7+max(0,offset-delta)*.43
                          -.18*min(jump,60)-.065*transplanted+rng.u();
                }
                if(score>=bestScore||!repair(c,parent,donor,maxCost))continue;
                score+=int(c.values.size())-c.common-c.fromA-c.fromB;
                ++valid;
                if(score<bestScore){bestScore=score;win=std::move(c);}
            }
        }
        if(win.values.empty())win.values=parent.seq;
        if(force){
            unordered_set<u64> have(win.values.begin(),win.values.end());
            for(auto v:parent.seq)if(!have.count(v)&&rng(3)!=0)win.ban.push_back(v);
        }
        return win;
    }
    vector<u64> pin(const vector<u64>&locks){
        vector<u64> held;
        for(auto v:locks){
            int s=look(v);
            if(s<0||!removable(s)||s==one)continue;
            isT[s]=true;setRemM(s);held.push_back(v);++locked;
        }
        touchR();return held;
    }
    void release(vector<u64>&held){
        for(u64 v:held){
            int s=look(v);if(s<0||!isT[s])abort();
            isT[s]=false;setRemM(s);
        }
        held.clear();touchR();
    }
    Graph run(const Child&c,double t,double hi,double lo,int kind){
        if(!loadSet(c.values))abort();
        nlAge=1<<30;best=startLen=cost();bestSet=curSetOrdered();cap=4;
        oldBranch.clear();oldBranch.insert(c.ban.begin(),c.ban.end());
        auto held=pin(mode==2?vector<u64>{}:c.locks);
        if(!held.empty())pruneAll(-1);
        int placed=cost(),countLocks=held.size();
        double begin=clk(),tEnd=min(begin+t,end);
        int steps=clamp(int(t/.26),8,4000);Graph winner;
        double lower=log(lo/hi);
        for(int i=0;i<steps;i++){
            if(i>=steps*(kind==1?.26:.06)){
                if(!held.empty())release(held);
                if(!oldBranch.empty())oldBranch.clear();
            }
            double now=clk();if(now>=tEnd)break;
            double dt=begin+(tEnd-begin)*(i+1)/steps-now;
            if(dt>.0002){
                auto a=[&](int j){return hi*exp(lower*pow(double(j)/steps,.92));};
                coolLoop(now,dt,a(i),a(i+1));
            }
            if(cost()>limit+6&&winner.n&&rng(5))continue;
            if(!temp->loadSet(curSetOrdered()))abort();
            temp->pruneAll(-1);++snapshot;
            if(winner.n&&temp->cost()>winner.n&&temp->cost()>=limit)continue;
            Graph snap(*temp,++origin);evaluate(snap);
            if(snap.n<=baseLen+2)frontier.store(snap,rng);
            if(!winner.n||snap.n<winner.n||(snap.n==winner.n&&rng(3)==0))winner=std::move(snap);
        }
        if(!held.empty())release(held);
        oldBranch.clear();gcMode=false;pruneAll(-1);
        Graph last(*this,++origin);evaluate(last);
        if(!winner.n||last.n<winner.n)winner=last;
        frontier.store(winner,rng);frontier.store(last,rng);
        if(winner.n<=baseLen+1)bank.store(winner,rng);
        if(last.n<=baseLen+2)bank.store(last,rng);
        if(mode>=4&&winner.n<=baseLen+8&&winner.dist(root)>baseLen/4)remote.store(winner,rng);
        int retained=0;for(u64 v:c.locks)retained+=winner.has(v);
        printf("RUN %d %.4f %d %.4f %d %d %d %d %d %d %d %d %d %d\n",gen,when(),kind,
               clk()-begin,int(c.values.size()),placed,winner.n,last.n,winner.dist(root),
               c.fromA,c.fromB,countLocks,retained,limit);fflush(stdout);
        return winner;
    }
    void experiment(int budget,int known,int variant,double secs,double segment,const vector<vector<u64>>&initial){
        start=clk();end=start+secs;mode=variant;baseLen=limit=budget;goal=known;
        for(const auto&values:initial){
            if(!temp->loadSet(values))abort();
            Graph g(*temp,++origin);if(!root.n)root=g;
            bank.a.push_back(g);
            if(mode>=4&&g.dist(root)>baseLen/4)remote.store(g,rng);
            if(g.n<=baseLen+2)frontier.store(g,rng);
        }
        if(frontier.a.empty())frontier.a.push_back(root);
        bestRaw=root.n;
        printf("INIT %d %d %zu %zu\n",baseLen,goal,bank.a.size(),frontier.a.size());fflush(stdout);
        while(clk()+.015<end){
            ++gen;double dt=min(segment,end-clk());double until=clk()+dt;
            Graph adult=root;int anchor=0;
            if(mode&&gen%5!=1){
                anchor=choose(frontier.a,gen%5==0);adult=frontier.a[anchor];
                frontier.a[anchor].episodes++;
            }
            if(mode>=4&&gen%4==3&&!remote.a.empty())adult=remote.a[choose(remote.a)];
            Graph champ;Child champion;double top=1e15;
            bool deepRound=mode>=4&&gen%3!=2;
            int rounds=!mode?0:dt<1?2:4;
            for(int k=0;k<rounds&&clk()<until-.01;k++){
                Child offspring=make(adult,deepRound?k!=0:(k%2)==1);
                double slice=min(6.,dt*(mode==3?.08:.034));
                if(slice<.001)break;
                double hi=.55+1.25*rng.u();
                auto g=run(offspring,slice,hi,.017,1);
                double value=g.n-.025*min(52,g.dist(adult))+rng.u()*.8;
                if(deepRound)value-=.068*min(62,g.dist(root))+.063*min(46,g.dist(adult));
                if(value<top){
                    top=value;champ=g;champion.locks.clear();champion.ban.clear();
                    if(deepRound){
                        for(u64 v:offspring.locks)if(g.has(v))champion.locks.push_back(v);
                        for(u64 v:offspring.ban)if(!g.has(v))champion.ban.push_back(v);
                    }
                }
            }
            if(!champ.n||champ.n>min(baseLen+(deepRound?7:4),adult.n+(deepRound?6:3))){champ=adult;champion={};}
            if(mode&&gen%4==0&&champ.n>baseLen+1){champ=root;champion={};}
            double hi=gen%3==1?.68:gen%3==2?.32:1.15;
            champion.values=champ.seq;
            Graph g=run(champion,max(.002,until-clk()),hi,.0026,2);
            emit("SET",g);
            if(g.n<limit)evaluate(g,true);
            int d=frontier.distance(g);
            for(auto&x:frontier.a)if(x.ord==adult.ord){
                double score=clamp(double(adult.n-g.n),-1.,2.)+min(.6,.012*g.dist(adult));
                x.reward=.6*x.reward+.4*score;
            }
            printf("GEN %d %.4f %d %d %d %d %d %zu %zu %lld %lld\n",gen,when(),adult.n,champ.n,g.n,g.dist(adult),d,bank.a.size(),frontier.a.size(),splices,valid);
            fflush(stdout);
        }
        for(auto&g:frontier.a){
            emit("END",g);if(g.n<limit)evaluate(g,true);
        }
        printf("DONE %.4f %d %d %lld %lld %lld %lld %lld %lld %lld %lld\n",when(),limit,bestRaw,nAdd,nRb,splices,valid,locked,snapshot,planned,nMiss+nBad);
        fflush(stdout);
    }
};
int main(){
    gCpuClk=true;auto db=loadPuzzles("data/puzzles.csv");
    string k;u64 seed;int mode,limit,goal,count;double seconds,segment;
    while(cin>>k>>seed>>mode>>limit>>goal>>seconds>>segment>>count){
        vector<vector<u64>> initial(count);
        for(auto&v:initial){int n;cin>>n;v.resize(n);for(auto&x:v)cin>>x;}
        auto w=make_unique<Population>(db.at(k),seed);
        w->experiment(limit,goal,mode,seconds,segment,initial);
    }
    return 0;
}
