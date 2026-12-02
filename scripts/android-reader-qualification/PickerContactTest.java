package org.kiwix.workbench.qa012.test;
final class PickerContactTest {
  static PickerContact.Pin<String> pin(int change){return new PickerContact.Pin<>(change==1?2:1,change==2?2:1,new String(change==3?"other":"row"),change==4?"moved":"raw",change==5?"container2":"container",change==6?"list2":"list");}
  static void scenario(int c,int expectedReads,String failure){
    PickerContact.Pin<String> base=pin(0);int[] reads={0},contacts={0};Object[] last={null};String error=null;
    try {String selected=PickerContact.acquire(base,new PickerContact.Source<String>(){
      public PickerContact.Pin<String> read(){int n=++reads[0];if(c==7 && n==2 || c==10 && n==1)throw new IllegalStateException("picker session changed");if(c==11 && n==2)return null;PickerContact.Pin<String> p=pin(n==2?c:0);last[0]=p.row;return p;}
      public boolean fresh(){return c!=8 && (c!=12 || reads[0]==1);}
      public boolean inTime(){return c!=9 || reads[0]<2;}
    });if(selected!=last[0]||selected==base.row)throw new AssertionError("stale node");contacts[0]++;}
    catch(IllegalStateException ex){error=ex.getMessage();}
    if(!java.util.Objects.equals(error,failure)||reads[0]!=expectedReads||contacts[0]!=(error==null?1:0))throw new AssertionError("case "+c+": "+error);
  }
  static void landing(){
    int[] idle={0},read={0},contacts={0};
    // Missing, moving and finally two stable observations of the same drawer row.
    PickerContact.Pin<String> initial=PickerContact.first(new PickerContact.Landing<String>(){
      public void settle(){if(idle[0]!=read[0])throw new AssertionError("read/settle order");idle[0]++;}
      public PickerContact.Pin<String> read(){read[0]++;if(read[0]!=idle[0])throw new AssertionError("premature capture");return read[0]==1?null:pin(read[0]==2?4:0);}
      public boolean inTime(){return read[0]<5;}
    },"absent");
    if(initial==null || idle[0]!=4 || read[0]!=4)throw new AssertionError("moving landing");
    try {PickerContact.acquire(initial,new PickerContact.Source<String>(){
      public PickerContact.Pin<String> read(){return pin(4);}
      public boolean fresh(){return true;} public boolean inTime(){return true;}
    });contacts[0]++;}catch(IllegalStateException e){if(!"picker bounds changed".equals(e.getMessage()))throw e;}
    if(contacts[0]!=0 || idle[0]!=4)throw new AssertionError("retried moved original");
    try {PickerContact.first(new PickerContact.Landing<String>(){
      int reads; public void settle(){}
      public PickerContact.Pin<String> read(){return pin(++reads==1?0:3);}
      public boolean inTime(){return reads<3;}
    },"absent");throw new AssertionError("accepted replacement row while settling");}
    catch(IllegalStateException e){if(!"picker row changed".equals(e.getMessage()))throw e;}
    try {PickerContact.first(new PickerContact.Landing<String>(){
      boolean live=true; public void settle(){live=false;}
      public PickerContact.Pin<String> read(){throw new AssertionError("captured after deadline");}
      public boolean inTime(){return live;}
    },"absent");throw new AssertionError("accepted expired landing");}
    catch(IllegalStateException e){if(!"absent".equals(e.getMessage()))throw e;}
  }
  public static void main(String[] args){
    landing();scenario(0,2,null);scenario(1,2,"picker window changed");scenario(2,2,"picker action changed");
    scenario(3,2,"picker row changed");scenario(4,2,"picker bounds changed");
    for(int i=5;i<=6;i++)scenario(i,2,"picker listing changed");
    scenario(7,2,"picker session changed");scenario(8,1,"picker proof expired");scenario(9,2,"stage timeout");
    scenario(10,1,"picker session changed");scenario(11,2,"picker target missing");scenario(12,2,"picker proof expired");
    System.out.println("PASS pre-input settling, immutable baseline, two fresh pins and distinct refusal paths");
  }
}
